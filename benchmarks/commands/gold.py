"""`gold live`: 원천 회의에 두 계열의 내용 단위 정답을 붙여 튜닝·보류 데이터셋을 씁니다. 구독 경로라 과금되지 않습니다.

회의 하나 → 몇 개 → 전체 순으로 넓혀 갑니다. 판정은 캐시에 남아, 넓힐 때 앞서 한 회의는 다시 부르지 않습니다.
"""

import argparse
import asyncio
import hashlib
import time

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.grading.models.families import Family, SubscriptionFamilies
from benchmarks.grading.models.rubric import judge_resources
from benchmarks.live.gold.agreement import GoldPrompts, MeetingGold, build_meeting_gold
from benchmarks.live.gold.dataset import GoldRelease, Split, write_gold_datasets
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
    live.set_defaults(handler=_live)


def _live(args: argparse.Namespace, settings: BenchmarkSettings, _archive: ResultArchive) -> int:
    root = settings.paths.datasets
    wanted = [m for m in args.meetings.split(",") if m]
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
    for name in write_gold_datasets(root, args.source, golds, sessions, release, split):
        print(f"썼습니다: {name}")
    return 0 if not any(gold.failed for gold in golds) else 1


async def _build_all(
    families: SubscriptionFamilies, prompts: GoldPrompts, sessions: list[TranscriptSession]
) -> list[MeetingGold]:
    async def one(session: TranscriptSession) -> MeetingGold:
        started = time.monotonic()
        gold = await build_meeting_gold(families.ask, prompts, session)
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
