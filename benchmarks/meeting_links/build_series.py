"""공개 연속 회의를 한국어로 옮기고 실시간 분류·회의 요약을 돌려 `series/<id>.json` 으로 씁니다.

    uv run python -m benchmarks.meeting_links.build_series --source ami --limit-series 2
    uv run python -m benchmarks.meeting_links.build_series --source ami --session ES2003a   # 회의 하나만

모델은 전부 Codex 구독 `gpt-6-luna`/low 입니다. 번역·분류·요약은 회의마다 캐시되고 이미 쓴 묶음은 건너뜁니다.
실패한 배치·요약이 남은 묶음은 쓰지 않습니다 — 다음 실행이 그 회의만 다시 돌립니다.
"""

import argparse
import asyncio
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from benchmarks.datasets.loading import TranscriptSession, load_store_sessions
from benchmarks.meeting_links.classify import CountingRegistry, classify_session
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME
from benchmarks.meeting_links.translate import translate_session
from heymoa.infrastructure.policies.loading import Policies, load_policies

_STORE = Path("/home/min/Projects/HeyMoa/heymoa-ai/datasets/store")
"""본문은 dev 체크아웃의 store 에만 있습니다. 실험 워크트리의 store 는 비어 있습니다."""
_DATASETS = {
    "ami": "ami-meetings-171",
    "w3ctag": "w3ctag-meetings-534",
    "tc39": "tc39-plenary-meetings-274",
    "nodejs": "nodejs-tsc-meetings-400",
    "wasm": "wasm-cg-meetings-808",
    "openjs": "openjs-cpc-meetings-213",
    "parlamint-ko": "parlamint-es-ko-meetings-30",
    "icsi": "qmsum-specific-queries-1576",
}
_PRETRANSLATED = {"parlamint-ko"}
_ICSI_WINDOW = 4
"""ICSI 는 회의가 길어 번역·분류 비용이 커서 연속 4회의씩 묶습니다."""
"""store 가 이미 한국어 번역본인 원천입니다. 번역을 건너뛰고 분류만 합니다."""
_MODEL = ("gpt-6-luna", "low")
"""운영 실시간 분류는 minimal 인데 Codex 의 gpt-6-luna 는 minimal 을 400 으로 거절합니다(none·low… 만 받음).
요약(`meeting-analysis.yml`)·번역과 같은 low 로 돌립니다."""


def main() -> None:
    asyncio.run(_build(_args()))


async def _build(args: argparse.Namespace) -> None:
    os.environ["MEETING_LINKS_BATCH_LINES"] = str(args.batch_lines)
    sessions = {s.session_id: s for s in load_store_sessions(_STORE / _DATASETS[args.source])}
    policies = load_policies()
    models = CountingRegistry(CodexRegistry(*_MODEL))
    translator = None if args.source in _PRETRANSLATED else models.inner.chat_model(None)
    gate = asyncio.Semaphore(args.concurrency)
    if args.session:
        done = await _meeting(translator, models, policies, sessions[args.session], gate)
        print(json.dumps(done, ensure_ascii=False))
        return
    for series_id, members in list(_series(args.source, sessions))[: args.limit_series]:
        path = EXPERIMENT_HOME / "series" / f"{series_id.replace(':', '_').replace('/', '__')}.json"
        if path.exists():
            continue
        started = time.monotonic()
        meetings = await asyncio.gather(
            *(_meeting(translator, models, policies, sessions[sid], gate) for sid, _ in members)
        )
        if failed := [m["id"] for m in meetings if m["errors"]]:
            print(f"{series_id}: 실패가 남은 회의 {failed} — 묶음을 쓰지 않습니다")
            continue
        body = {
            "id": series_id if ":" in series_id else f"{args.source}:{series_id}",
            "source": args.source,
            "meetings": [
                m | {"date": day, "title": sid}
                for m, (sid, day) in zip(meetings, members, strict=True)
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        print(f"{series_id}: {len(members)}회의 {time.monotonic() - started:.0f}초 → {path}")


async def _meeting(
    translator: Any,
    models: CountingRegistry,
    policies: Policies,
    session: TranscriptSession,
    gate: asyncio.Semaphore,
) -> dict[str, Any]:
    translated = (
        session if translator is None else await translate_session(translator, session, gate)
    )
    # 분류는 배치가 원장을 이어받아 회의 안에서 순서대로 돕니다. 동시성은 회의 단위입니다.
    async with gate:
        classified = await classify_session(models, policies, translated)
    return {
        "id": session.session_id,
        "utterances": [[u.sequence, u.speaker, u.text] for u in translated.utterances],
        **{
            key: classified[key]
            for key in ("proposals", "sections", "summary", "uncovered", "outside", "errors")
        },
    }


def _series(
    source: str, sessions: dict[str, TranscriptSession]
) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    """(묶음 id, [(세션 id, 날짜)]) 를 냅니다. AMI 는 같은 팀 시나리오 a→d, 나머지는 `series_catalog` 입니다."""
    if source == "icsi":
        # ICSI 연구 그룹(Bed·Bmr·Bro…)의 연속 주간 회의입니다. 번호가 순서라 묶음 안 번호순으로 가짜 날짜를 줍니다
        groups: dict[str, list[str]] = {}
        for sid in sorted(sessions):
            if sid[:1] == "B" and sid[1:4].isalpha() is False and sid[3:].isdigit():
                groups.setdefault(sid[:3], []).append(sid)
        for group, members in groups.items():
            for start in range(0, len(members) - _ICSI_WINDOW + 1, _ICSI_WINDOW):
                window = members[start : start + _ICSI_WINDOW]
                yield (
                    f"icsi:{group}-{start // _ICSI_WINDOW}",
                    [(sid, f"2000-01-{i + 1:02d}") for i, sid in enumerate(window)],
                )
        return
    if source != "ami":
        # 다른 작업이 만드는 파일이라 이 자리에서만 가져옵니다.
        from benchmarks.meeting_links.series_catalog import series_of

        window = None if source in _PRETRANSLATED else 6
        for series_id, members in series_of(_DATASETS[source], window=window):
            yield series_id, list(members)
        return
    by_team: dict[str, list[str]] = {}
    for sid in sorted(sessions):
        if sessions[sid].meeting_type == "scenario":
            by_team.setdefault(sid[:-1], []).append(sid)
    for team, members in by_team.items():
        if len(members) >= 2:
            # 날짜가 없어 묶음 안 순서로 가짜 날짜를 줍니다.
            yield f"ami:{team}", [(sid, f"2000-01-{i + 1:02d}") for i, sid in enumerate(members)]


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=tuple(_DATASETS), default="ami")
    parser.add_argument("--limit-series", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument(
        "--batch-lines",
        type=int,
        default=24,
        help="실시간 분류 배치 줄 수. 운영은 6, 호출을 줄이려고 기본 24",
    )
    parser.add_argument("--session", help="묶음 대신 회의 하나만 옮기고 분류합니다(시험용)")
    return parser.parse_args()


if __name__ == "__main__":
    main()
