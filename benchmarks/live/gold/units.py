"""한 계열이 회의 전사 전체를 읽고 내용 단위를 뽑습니다. 배치마다 뽑지 않고 회의 끝 상태로 씁니다."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.grading.models.families import Ask, Family

__all__ = ["KINDS", "Extraction", "GoldUnit", "extract_units", "render_transcript"]

KINDS = ("DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT")
"""실시간 추출(`live/context`)이 새 명제로 내는 종류와 같습니다. 정의가 다르면 회수율이 정의 차이를 잽니다."""

_WEIGHTS = ("core", "supporting")
_STATES = ("standing", "withdrawn")


@dataclass(frozen=True, slots=True)
class GoldUnit:
    source: Family
    text: str
    kind: str
    weight: str
    final_state: str
    sequences: tuple[int, ...]

    @property
    def is_core(self) -> bool:
        return self.weight == "core"


@dataclass(frozen=True, slots=True)
class Extraction:
    units: tuple[GoldUnit, ...]
    out_of_range: int
    """근거 줄이 회의 범위 밖이라 버린 단위 수입니다."""

    failed: bool
    """계열이 끝내 답하지 않았습니다. 그 회의는 정답에서 뺍니다."""


def render_transcript(session: TranscriptSession) -> str:
    """화자 없이 번호와 발화만 싣습니다. 실시간 lane 도 화자를 모릅니다."""
    lines = sorted(session.utterances, key=lambda line: line.sequence)
    return "TRANSCRIPT:\n" + "\n".join(f"{line.sequence} {line.text}" for line in lines)


async def extract_units(
    ask: Ask, family: Family, prompt: str, session: TranscriptSession
) -> Extraction:
    got = await ask(family, prompt, render_transcript(session), _SCHEMA)
    if not got:
        return Extraction((), 0, failed=True)
    spoken = {line.sequence for line in session.utterances}
    kept = [_to_unit(family, raw) for raw in got["units"] if _within(raw["lines"], spoken)]
    return Extraction(tuple(kept), len(got["units"]) - len(kept), failed=False)


def _within(lines: Sequence[int], spoken: set[int]) -> bool:
    return bool(lines) and all(line in spoken for line in lines)


def _to_unit(family: Family, raw: dict[str, Any]) -> GoldUnit:
    return GoldUnit(
        family,
        raw["text"],
        raw["kind"],
        raw["weight"],
        raw["final_state"],
        tuple(sorted(set(raw["lines"]))),
    )


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_SCHEMA = _object(
    {
        "units": {
            "type": "array",
            "items": _object(
                {
                    "text": {"type": "string"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "weight": {"type": "string", "enum": list(_WEIGHTS)},
                    "final_state": {"type": "string", "enum": list(_STATES)},
                    "lines": {"type": "array", "items": {"type": "integer"}},
                }
            ),
        }
    }
)
