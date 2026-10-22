"""회의 하나의 정답: 두 계열이 각자 뽑은 단위와, 서로의 목록에 담겼는지(일치)입니다.

한 계열의 단위가 다른 계열의 목록에 담겼는지는 **목록을 낸 쪽이** 판정합니다. 자기가 뽑은 단위를 자기가
담겼다고 판정하지 않게 하려는 것입니다. 담김(`covered`)만 일치로 세고, 그 비율이 이 자의 천장입니다.
"""

import asyncio
from dataclasses import dataclass

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.grading.models.families import Ask, Family
from benchmarks.grading.units.cover import Cover, judge_cover
from benchmarks.live.gold.units import Extraction, GoldUnit, extract_units

__all__ = ["GoldPrompts", "MeetingGold", "build_meeting_gold", "record_line"]


@dataclass(frozen=True, slots=True)
class GoldPrompts:
    extract: str
    cover: str


@dataclass(frozen=True, slots=True)
class MeetingGold:
    session_id: str
    units: tuple[GoldUnit, ...]
    agreed: tuple[bool | None, ...]
    """단위마다 다른 계열의 목록에 담겼나입니다. 판정이 빠졌으면 None 입니다."""

    out_of_range: int
    failed: bool

    def ceiling(self, family: Family) -> tuple[int, int]:
        """그 계열의 단위 중 다른 계열 목록에 담긴 수와 전체 수입니다."""
        mine = [
            agreed
            for unit, agreed in zip(self.units, self.agreed, strict=True)
            if unit.source is family
        ]
        return sum(1 for agreed in mine if agreed), len(mine)


def record_line(kind: str, text: str, *, withdrawn: bool) -> str:
    """대조 판정에 싣는 기록 한 줄입니다. 학생 원장도 같은 모양으로 싣습니다."""
    return f"({kind}){' [withdrawn]' if withdrawn else ''} {text}"


async def build_meeting_gold(
    ask: Ask, prompts: GoldPrompts, session: TranscriptSession
) -> MeetingGold:
    sol, sonnet = await asyncio.gather(
        extract_units(ask, Family.SOL, prompts.extract, session),
        extract_units(ask, Family.SONNET, prompts.extract, session),
    )
    extractions = {Family.SOL: sol, Family.SONNET: sonnet}
    out_of_range = sol.out_of_range + sonnet.out_of_range
    if sol.failed or sonnet.failed:
        return MeetingGold(session.session_id, (), (), out_of_range, failed=True)
    covers = await asyncio.gather(
        *(_cross_cover(ask, prompts.cover, extractions, maker) for maker in Family)
    )
    units = tuple(unit for family in Family for unit in extractions[family].units)
    agreed = tuple(
        None if verdict is None else verdict is Cover.COVERED
        for verdicts in covers
        for verdict in verdicts
    )
    return MeetingGold(session.session_id, units, agreed, out_of_range, failed=False)


async def _cross_cover(
    ask: Ask, prompt: str, extractions: dict[Family, Extraction], maker: Family
) -> tuple[Cover | None, ...]:
    judge = maker.other()
    record = [
        record_line(unit.kind, unit.text, withdrawn=unit.final_state == "withdrawn")
        for unit in extractions[judge].units
    ]
    return await judge_cover(
        ask, judge, prompt, record, [unit.text for unit in extractions[maker].units]
    )
