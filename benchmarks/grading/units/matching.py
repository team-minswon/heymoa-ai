"""학생의 회의 끝 원장을 정답 단위와 맞댑니다. 회수는 교차로, 틀린 명제는 두 계열이 모두 볼 때만 셉니다.

- 회수: 한 계열이 뽑은 단위는 **다른 계열이** 원장에서 찾습니다. 자기가 뽑은 단위를 자기가 채점하지 않습니다
- 틀린 명제: 원장 명제마다 두 계열이 근거 발화와 대조하고, 둘 다 뒤틀림·지어냄이면 틀린 것입니다
- 종류 일치: 담긴 단위가 기댄 첫 기록 줄의 종류가 단위의 종류와 같은가입니다
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.grading.models.families import Ask, Family
from benchmarks.grading.units.cover import Cover, judge_cover, record_line, unit_line
from benchmarks.grading.units.gold import GoldRow

__all__ = ["FaithVerdict", "MatchPrompts", "UnitVerdict", "match_meeting"]

_FAITH_PER_CALL = 25
_CONTEXT_LINES = 2
"""근거 발화 앞에 붙이는 줄 수입니다. 앞말에서 주어를 복원한 명제를 지어냄으로 보지 않게 합니다."""

_WRONG = frozenset({"distorted", "fabricated"})


@dataclass(frozen=True, slots=True)
class MatchPrompts:
    cover: str
    faith: str


@dataclass(frozen=True, slots=True)
class UnitVerdict:
    gold: GoldRow
    verdict: Cover | None
    kind_match: bool | None
    """담긴 단위만 봅니다. 담기지 않았거나 기댄 줄이 없으면 None 입니다."""


@dataclass(frozen=True, slots=True)
class FaithVerdict:
    proposal_id: str
    verdicts: Mapping[Family, str | None]

    @property
    def is_missing(self) -> bool:
        return any(verdict is None for verdict in self.verdicts.values())

    @property
    def is_wrong(self) -> bool:
        return not self.is_missing and all(v in _WRONG for v in self.verdicts.values())


async def match_meeting(
    ask: Ask,
    prompts: MatchPrompts,
    heads: Sequence[Mapping[str, Any]],
    session: TranscriptSession,
    gold: Sequence[GoldRow],
) -> tuple[tuple[UnitVerdict, ...], tuple[FaithVerdict, ...]]:
    """회의 하나의 단위 판정과 명제 판정입니다. `heads` 는 마지막 배치 뒤 원장 명제입니다."""
    record = [
        record_line(h["kind"], h["content"], withdrawn=h["close_reason"] == "RETRACTED")
        for h in heads
    ]
    covered, faiths = await asyncio.gather(
        asyncio.gather(*(_cover(ask, prompts.cover, record, heads, gold, f) for f in Family)),
        _faiths(ask, prompts.faith, heads, session),
    )
    return tuple(verdict for part in covered for verdict in part), faiths


async def _cover(
    ask: Ask,
    prompt: str,
    record: list[str],
    heads: Sequence[Mapping[str, Any]],
    gold: Sequence[GoldRow],
    source: Family,
) -> tuple[UnitVerdict, ...]:
    mine = [row for row in gold if row.source is source]
    looked = [unit_line(r.content, withdrawn=r.final_state == "withdrawn") for r in mine]
    answers = await judge_cover(ask, source.other(), prompt, record, looked)
    verdicts = []
    for row, answer in zip(mine, answers, strict=True):
        if answer is None:
            verdicts.append(UnitVerdict(row, None, None))
            continue
        cited = [heads[n - 1] for n in answer.rows if 0 < n <= len(heads)]
        matched = (
            cited[0]["kind"] == row.kind if answer.verdict is Cover.COVERED and cited else None
        )
        verdicts.append(UnitVerdict(row, answer.verdict, matched))
    return tuple(verdicts)


async def _faiths(
    ask: Ask, prompt: str, heads: Sequence[Mapping[str, Any]], session: TranscriptSession
) -> tuple[FaithVerdict, ...]:
    said = {line.sequence: line.text for line in session.utterances}
    sequence_of = {str(segment_id_of(session.session_id, n)): n for n in said}
    chunks = [heads[i : i + _FAITH_PER_CALL] for i in range(0, len(heads), _FAITH_PER_CALL)]
    judged = await asyncio.gather(
        *(_faith_chunk(ask, prompt, chunk, said, sequence_of) for chunk in chunks)
    )
    return tuple(verdict for part in judged for verdict in part)


async def _faith_chunk(
    ask: Ask,
    prompt: str,
    chunk: Sequence[Mapping[str, Any]],
    said: Mapping[int, str],
    sequence_of: Mapping[str, int],
) -> tuple[FaithVerdict, ...]:
    labels = [f"R{n}" for n in range(1, len(chunk) + 1)]
    human = "ITEMS:\n" + "\n\n".join(
        f"{label} ({head['kind']}) {head['content']}\nevidence:\n"
        + _evidence(head, said, sequence_of)
        for label, head in zip(labels, chunk, strict=True)
    )
    answers = await asyncio.gather(*(ask(f, prompt, human, _faith_schema(labels)) for f in Family))
    by_family = {
        family: {item["r"]: item["verdict"] for item in (got or {}).get("faiths", [])}
        for family, got in zip(Family, answers, strict=True)
    }
    return tuple(
        FaithVerdict(head["id"], {f: by_family[f].get(label) for f in Family})
        for label, head in zip(labels, chunk, strict=True)
    )


def _evidence(
    head: Mapping[str, Any], said: Mapping[int, str], sequence_of: Mapping[str, int]
) -> str:
    cited = sorted(
        {sequence_of[c["segment_id"]] for c in head["citations"] if c["segment_id"] in sequence_of}
    )
    if not cited:
        return "(none)"
    shown = sorted({n for c in cited for n in range(c - _CONTEXT_LINES, c + 1)})
    return "\n".join(f"{n} {said[n]}" for n in shown if n in said)


def _faith_schema(labels: list[str]) -> dict[str, Any]:
    item = {
        "type": "object",
        "properties": {
            "r": {"type": "string", "enum": labels},
            "verdict": {"type": "string", "enum": ["faithful", "distorted", "fabricated"]},
        },
        "required": ["r", "verdict"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"faiths": {"type": "array", "items": item}},
        "required": ["faiths"],
        "additionalProperties": False,
    }
