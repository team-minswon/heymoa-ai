"""`gold live`: 원천 회의에 두 계열의 내용 단위 정답을 붙여 튜닝·보류 데이터셋을 씁니다. 구독 경로라 과금되지 않습니다.

`gold meeting`: 그 정답 데이터셋 하나를 회의 뒤 요약의 정답 카드로 옮깁니다. 모델을 부르지 않습니다.

회의 하나 → 몇 개 → 전체 순으로 넓혀 갑니다. 판정은 캐시에 남아, 넓힐 때 앞서 한 회의는 다시 부르지 않습니다.
"""

import argparse
import asyncio
import hashlib
import time
from typing import Any

import yaml

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.grading.models.families import Family, SubscriptionFamilies
from benchmarks.grading.models.rubric import judge_resources
from benchmarks.grading.units.cover import judge_cover
from benchmarks.live.gold.agreement import GoldPrompts, MeetingGold, build_meeting_gold
from benchmarks.live.gold.dataset import GoldRelease, Split, write_gold_datasets
from benchmarks.meeting.gold import write_meeting_gold
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive
from heymoa.domain.value_objects.language import Language

__all__ = ["add_gold"]

_CACHE = "live-gold-units"


def add_gold(parser: argparse.ArgumentParser) -> None:
    lanes = parser.add_subparsers(dest="gold_lane", required=True)
    live = lanes.add_parser("live", help="실시간 축의 내용 단위 정답 데이터셋을 씁니다")
    live.add_argument("--source", required=True, help="원천 데이터셋 카드 이름입니다")
    live.add_argument("--meetings", required=True, help="쉼표로 이은 회의 id 입니다")
    live.add_argument("--version", required=True, help="정답 버전입니다(gold-v1 …)")
    live.add_argument("--reason", required=True, help="이 버전을 만든 이유입니다. 카드에 남습니다")
    live.add_argument("--seed", type=int, required=True, help="시리즈 분할의 시드입니다")
    live.add_argument(
        "--holdout-share", type=float, required=True, help="보류 셋 시리즈 비율입니다"
    )
    live.add_argument(
        "--prefix", default="ami-en", help="쓸 데이터셋 이름의 앞머리 `<원천>-<언어>` 입니다"
    )
    live.set_defaults(handler=_live)
    meeting = lanes.add_parser(
        "meeting", help="실시간 정답 데이터셋을 회의 뒤 요약의 정답 카드로 옮깁니다"
    )
    meeting.add_argument("source", help="실시간 정답 데이터셋 카드 이름입니다")
    meeting.add_argument("target", help="요약 정답 카드 이름입니다")
    meeting.add_argument("--version", required=True, help="옮길 정답 단위 버전입니다(gold-v1 …)")
    meeting.set_defaults(handler=_meeting)
    anchors = lanes.add_parser(
        "anchors", help="정답 대조 판정자가 앵커마다 기대한 답을 내는지 두 계열로 확인합니다"
    )
    anchors.set_defaults(handler=_anchors)


def _live(args: argparse.Namespace, settings: BenchmarkSettings, _archive: ResultArchive) -> int:
    root = settings.paths.datasets
    wanted = list(dict.fromkeys(m for m in args.meetings.split(",") if m))
    sessions = {
        s.session_id: s
        for s in load_sessions(load_card(args.source, root=root), root=root).sessions
        if s.session_id in wanted
    }
    if missing := sorted(set(wanted) - sessions.keys()):
        print(f"{args.source} 에 없는 회의입니다: {', '.join(missing)}")
        return 2
    folder = judge_resources(Language.EN) / "units"
    prompts = GoldPrompts(
        (folder / "extract.md").read_text("utf-8"), (folder / "cover.md").read_text("utf-8")
    )
    judges = settings.unit_judges
    families = SubscriptionFamilies(judges, _CACHE)
    golds = asyncio.run(_build_all(families, prompts, [sessions[m] for m in wanted]))
    release = GoldRelease(
        args.version,
        f"sol {judges.sol_model} {judges.sol_effort} · sonnet {judges.sonnet_model}",
        f"extract {_short(prompts.extract)} · cover {_short(prompts.cover)}",
        args.reason,
    )
    split = Split(args.seed, args.holdout_share)
    for name in write_gold_datasets(
        root, args.source, golds, sessions, release, split, args.prefix
    ):
        print(f"썼습니다: {name}")
    return 0 if not any(gold.failed for gold in golds) else 1


def _meeting(args: argparse.Namespace, settings: BenchmarkSettings, _archive: ResultArchive) -> int:
    try:
        counts = write_meeting_gold(settings.paths.datasets, args.source, args.target, args.version)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(error)
        return 2
    print(f"{args.target}: 회의 {len(counts)} · 명제 {sum(counts.values())}")
    return 0


async def _build_all(
    families: SubscriptionFamilies, prompts: GoldPrompts, sessions: list[TranscriptSession]
) -> list[MeetingGold]:
    async def one(session: TranscriptSession) -> MeetingGold:
        started = time.monotonic()
        try:
            gold = await build_meeting_gold(families.ask, prompts, session)
        except Exception as error:  # noqa: BLE001 — 답의 모양이 틀린 회의는 실패로 빼고 다음 회의로 갑니다
            print(f"{session.session_id}: {type(error).__name__}")
            gold = MeetingGold(session.session_id, (), (), 0, failed=True)
        _report(gold, time.monotonic() - started)
        return gold

    return list(await asyncio.gather(*(one(session) for session in sessions)))


def _report(gold: MeetingGold, seconds: float) -> None:
    if gold.failed:
        print(f"{gold.session_id}: 실패 · 범위 밖 {gold.out_of_range} · {seconds:.0f}초")
        return
    ceilings = " · ".join(f"{f.value} {c}/{n}" for f in Family for c, n in [gold.ceiling(f)])
    missing = sum(1 for agreed in gold.agreed if agreed is None)
    print(
        f"{gold.session_id}: 단위 {len(gold.units)} · 일치 {ceilings} · 판정 빠짐 {missing}"
        f" · 범위 밖 {gold.out_of_range} · {seconds:.0f}초"
    )


def _short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _anchors(
    _args: argparse.Namespace, settings: BenchmarkSettings, _archive: ResultArchive
) -> int:
    folder = judge_resources(Language.EN) / "units"
    anchors = yaml.safe_load((folder / "anchors.yaml").read_text("utf-8"))
    prompt = (folder / "cover.md").read_text("utf-8")
    families = SubscriptionFamilies(settings.unit_judges, _CACHE)
    misses = asyncio.run(_missed_anchors(families, prompt, anchors))
    for name, family, got, expected in misses:
        print(f"어긋남: {name} · {family.value} {got} (기대 {expected})")
    print(f"앵커 {len(anchors)}개 · 두 계열 · 어긋남 {len(misses)}")
    return 1 if misses else 0


async def _missed_anchors(
    families: SubscriptionFamilies, prompt: str, anchors: list[dict[str, Any]]
) -> list[tuple[str, Family, str, str]]:
    async def one(anchor: dict[str, Any], family: Family) -> tuple[str, Family, str, str] | None:
        (answer,) = await judge_cover(
            families.ask, family, prompt, anchor["record"], [anchor["unit"]]
        )
        got = "판정 빠짐" if answer is None else answer.verdict.value
        return (
            None if got == anchor["expected"] else (anchor["name"], family, got, anchor["expected"])
        )

    found = await asyncio.gather(*(one(a, f) for a in anchors for f in Family))
    return [miss for miss in found if miss is not None]
