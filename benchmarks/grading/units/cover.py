"""내용 단위마다 기록에 담겼는지를 한 계열에게 묻습니다. 정답 일치와 학생 회수가 같이 씁니다."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from benchmarks.grading.models.families import Ask, Family

__all__ = ["Cover", "CoverAnswer", "judge_cover", "record_line", "unit_line"]


class Cover(StrEnum):
    COVERED = "covered"
    PARTIAL = "partial"
    ABSENT = "absent"


@dataclass(frozen=True, slots=True)
class CoverAnswer:
    verdict: Cover
    rows: tuple[int, ...]
    """판정자가 기댄 기록 줄 번호(1부터)입니다."""


def record_line(kind: str, text: str, *, withdrawn: bool) -> str:
    """대조 판정에 싣는 기록 한 줄입니다. 정답 일치의 상대 목록과 학생 원장이 같은 모양입니다."""
    return f"({kind}){' [withdrawn]' if withdrawn else ''} {text}"


def unit_line(text: str, *, withdrawn: bool) -> str:
    """찾을 단위 한 줄입니다. 철회된 결정은 철회를 담은 기록으로만 맞습니다."""
    return f"[withdrawn] {text}" if withdrawn else text


async def judge_cover(
    ask: Ask, judge: Family, prompt: str, record: Sequence[str], units: Sequence[str]
) -> tuple[CoverAnswer | None, ...]:
    """단위 순서대로 판정입니다. 판정자가 답하지 않았거나 빠뜨린 단위는 None 입니다.

    Args:
        record: `R<번호>` 를 붙여 실을 기록 줄입니다. 종류·철회 표시까지 부르는 쪽이 적습니다.
        units: `U<번호>` 를 붙여 실을 단위 문장입니다.
    """
    if not units:
        return ()
    human = (
        "RECORD:\n"
        + ("\n".join(f"R{n} {line}" for n, line in enumerate(record, 1)) or "(empty)")
        + "\n\nUNITS:\n"
        + "\n".join(f"U{n} {text}" for n, text in enumerate(units, 1))
    )
    got = await ask(judge, prompt, human, _schema(len(units), len(record)))
    answers: dict[str, CoverAnswer] = {}
    for item in (got or {}).get("covers", []):
        # 같은 단위를 두 번 판정하면 첫 판정을 씁니다. 정밀 판정(`parse_precision_output`)과 같은 규약입니다.
        answers.setdefault(
            item["u"],
            CoverAnswer(
                Cover(item["verdict"]), tuple(int(row.removeprefix("R")) for row in item["rows"])
            ),
        )
    return tuple(answers.get(f"U{n}") for n in range(1, len(units) + 1))


def _schema(units: int, rows: int) -> dict[str, Any]:
    item = {
        "type": "object",
        "properties": {
            "u": {"type": "string", "enum": [f"U{n}" for n in range(1, units + 1)]},
            "verdict": {"type": "string", "enum": [c.value for c in Cover]},
            "rows": {"type": "array", "items": _row_label(rows)},
        },
        "required": ["u", "verdict", "rows"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"covers": {"type": "array", "items": item}},
        "required": ["covers"],
        "additionalProperties": False,
    }


def _row_label(rows: int) -> dict[str, Any]:
    """기록이 비면 고를 줄이 없어 enum 을 두지 않습니다. 빈 enum 은 스키마가 거절됩니다."""
    if not rows:
        return {"type": "string"}
    return {"type": "string", "enum": [f"R{n}" for n in range(1, rows + 1)]}
