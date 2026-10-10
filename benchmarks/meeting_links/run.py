"""teacher·student 한 회차입니다. 둘이 같은 입력·같은 프롬프트로 판정하고 Claude Sonnet 이 채점합니다.

    uv run python -m benchmarks.meeting_links.run --tag base --split tune

결과는 `EXPERIMENT_HOME/runs/<시각>-<tag>/` 에 남고 레포에는 안 남습니다.
"""

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from benchmarks.meeting_links.agenda import aggregate_agenda_links, judge_agenda_links
from benchmarks.meeting_links.archive import push_run_quietly
from benchmarks.meeting_links.cache import JsonCache, fingerprint
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, Meeting, load_all, split_of
from benchmarks.meeting_links.inject import INJECTED_PREFIX, apply_injections
from benchmarks.meeting_links.judge import judge_links
from benchmarks.meeting_links.linking import Link, link_series, load_prompts
from benchmarks.meeting_links.openrouter import OpenRouterRegistry
from benchmarks.meeting_links.report import summarize

_STUDENT_ONLY = frozenset({"se"})
"""SE 는 effort 가 low 인 모델(student)에만 걸립니다."""
_ROLES = {
    "student": ("gpt-6-luna", os.environ.get("MEETING_LINKS_STUDENT_EFFORT", "low")),
    "teacher": ("gpt-6-sol", "medium"),
}


async def main() -> None:
    args = _args()
    os.environ["MEETING_LINKS_RETRIEVAL"] = args.retrieval
    os.environ["MEETING_LINKS_FEATURES"] = args.features
    os.environ["MEETING_LINKS_INJECT_SET"] = args.inject_set
    series = [s for s in load_all() if args.split == "all" or split_of(s.id) == args.split]
    if args.sources:
        series = [s for s in series if s.source in args.sources.split(",")]
    series = series[: args.max_series] if args.max_series else series
    if args.max_meetings:
        series = [replace(s, meetings=s.meetings[: args.max_meetings]) for s in series]
    injected: list[dict[str, Any]] = []
    if args.inject:
        applied = [apply_injections(s) for s in series]
        series = [s for s, _ in applied]
        injected = [c for _, cases in applied for c in cases]
    source_of = {m.inputs.meeting_id: s.source for s in series for m in s.meetings}
    meetings: dict[str, Meeting] = {m.inputs.meeting_id: m for s in series for m in s.meetings}
    prompts = load_prompts()
    out = EXPERIMENT_HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.tag}"
    out.mkdir(parents=True)
    _write_manifest(out, args, series, prompts)
    (out / "injected.jsonl").write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in injected), "utf-8"
    )
    started = time.monotonic()
    rows: list[dict[str, Any]] = []
    calls: dict[str, list[int]] = {}
    traces: list[dict[str, Any]] = []
    structures: list[dict[str, Any]] = []
    teacher_cache = JsonCache("teacher-runs")
    # student 에만 걸리는 스위치는 teacher 결과를 바꾸지 않으므로 캐시 키에서 뺍니다
    teacher_features = ",".join(f for f in args.features.split(",") if f and f not in _STUDENT_ONLY)
    teacher_key = fingerprint(
        args.retrieval,
        teacher_features,
        prompts,
        _ROLES["teacher"],
        [
            (
                s.id,
                [m.inputs.meeting_id for m in s.meetings],
                [len(m.inputs.proposals) for m in s.meetings],
            )
            for s in series
        ],
    )
    for role, (model_name, effort) in _ROLES.items():
        if role not in args.roles.split(","):
            continue
        if role == "teacher" and (cached := teacher_cache.get(teacher_key)):
            # teacher 는 비교 기준이라 프롬프트·표본이 같으면 한 번 돈 결과를 다시 씁니다
            print(f"{time.strftime('%H:%M:%S')} teacher 캐시 재사용", flush=True)
            rows += cached["rows"]
            calls["teacher"] = cached["calls"]
            continue
        registry = OpenRouterRegistry if args.provider == "openrouter" else CodexRegistry
        model = registry(model_name, effort).chat_model(None)
        gate = asyncio.Semaphore(args.concurrency)
        print(f"{time.strftime('%H:%M:%S')} {role} 시작 · 묶음 {len(series)}", flush=True)
        results = await asyncio.gather(*(link_series(model, s, prompts, gate) for s in series))
        print(f"{time.strftime('%H:%M:%S')} {role} 끝", flush=True)
        for per_series in results:
            for result in per_series:
                calls.setdefault(role, []).append(result.calls)
                traces.append({"role": role, "meeting": result.meeting_id, "calls": result.traces})
                if result.structure:
                    structures.append(
                        {"role": role, "meeting": result.meeting_id, "attach": result.attach, "structure": result.structure}
                    )
                rows += [
                    {**_row(role, link), "source": source_of[link.meeting_id]}
                    for link in result.links
                ]
                rows += [
                    {"role": role, "meeting": result.meeting_id, "error": e} for e in result.errors
                ]
    if "teacher" in calls and not teacher_cache.get(teacher_key):
        teacher_cache.put(
            teacher_key,
            {
                "rows": [r for r in rows if r["role"] == "teacher"],
                "calls": calls.get("teacher", []),
            },
        )
    links = [r for r in rows if "error" not in r]
    unique = list(
        {r["key"]: r for r in links if not r["proposal"].startswith(INJECTED_PREFIX)}.values()
    )
    print(f"{time.strftime('%H:%M:%S')} 채점 시작 · 연결 {len(unique)}", flush=True)
    grades = await judge_links(unique, meetings, asyncio.Semaphore(args.judge_concurrency))
    for row in links:
        row.update(grades.get(row["key"], {}))
    agenda = aggregate_agenda_links(links, meetings)
    agenda_grades = await judge_agenda_links(agenda, asyncio.Semaphore(args.judge_concurrency))
    for pair in agenda:
        pair.update(agenda_grades.get(pair["key"], {}))
    (out / "agenda.jsonl").write_text(
        "\n".join(json.dumps(a, ensure_ascii=False) for a in agenda), "utf-8"
    )
    (out / "structure.jsonl").write_text(
        "\n".join(json.dumps(t, ensure_ascii=False) for t in structures), "utf-8"
    )
    (out / "traces.jsonl").write_text(
        "\n".join(json.dumps(t, ensure_ascii=False) for t in traces), "utf-8"
    )
    (out / "links.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), "utf-8"
    )
    report = summarize(links, calls, time.monotonic() - started, injected, agenda)
    (out / "summary.json").write_text(
        json.dumps(report["summary"], ensure_ascii=False, indent=2), "utf-8"
    )
    (out / "report.md").write_text(report["markdown"], "utf-8")
    print(out)
    push_run_quietly(out)
    print(report["markdown"][:3000])


def _row(role: str, link: Link) -> dict[str, Any]:
    key = f"{link.meeting_id}|{link.proposal_id}|{link.past.id}|{link.fate}"
    return {
        "role": role,
        "key": key,
        "meeting": link.meeting_id,
        "proposal": link.proposal_id,
        "kind": link.proposal_kind,
        "text": link.proposal_text,
        "evidence": list(link.proposal_evidence),
        "past": link.past.id,
        "past_meeting": link.past.meeting_id,
        "past_kind": link.past.kind,
        "past_text": link.past.content,
        "past_date": link.past.meeting_date,
        "past_evidence": list(link.past.sequences),
        "fate": link.fate,
        "reason": link.reason,
        "answers": dict(link.answers),
        "kept": link.kept,
        "dropped_by": list(link.dropped_by),
    }


def _write_manifest(
    out: Path, args: argparse.Namespace, series: list[Any], prompts: tuple[str, str]
) -> None:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain", "benchmarks/meeting_links"],
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    manifest = {
        "commit": commit,
        "dirty": dirty,
        "tag": args.tag,
        "retrieval": args.retrieval,
        "features": args.features,
        "inject_set": args.inject_set,
        "split": args.split,
        "roles": _ROLES,
        "judge": "claude sonnet (subscription)",
        "prompt_hashes": {
            n: hashlib.sha256(p.encode()).hexdigest()[:12]
            for n, p in zip(("candidate", "verify"), prompts, strict=True)
        },
        "series": [{"id": s.id, "source": s.source, "meetings": len(s.meetings)} for s in series],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--split", default="tune", choices=("tune", "holdout", "all"))
    parser.add_argument("--sources", default="")
    parser.add_argument("--max-series", type=int, default=0)
    parser.add_argument("--inject", action="store_true")
    parser.add_argument("--inject-set", default="v1", choices=("v1", "v2", "v3"))
    parser.add_argument("--retrieval", default="gram", choices=("gram", "rrf"))
    parser.add_argument("--features", default="", help="실험 스위치 쉼표 목록: b1,b2,a2")
    parser.add_argument("--max-meetings", type=int, default=0)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--judge-concurrency", type=int, default=3)
    parser.add_argument(
        "--provider", default="codex", choices=("codex", "openrouter"), help="openrouter 는 유료, 승인 뒤"
    )
    parser.add_argument("--roles", default="student,teacher", help="openrouter 계측은 student 만")
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main())
