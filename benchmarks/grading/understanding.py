"""회의 요약을 읽은 사용자가 핵심을 이해하는지 두 계열(sol·Sonnet)이 각각 매기고 `understanding.jsonl` 에 남깁니다.

지난 요약 실험 T1 의 `judge_core.py` 를 옮겼습니다. 판정자가 원문으로 핵심을 **먼저 스스로 정한 뒤** 요약만 읽은
사용자를 봅니다. 회의는 헤드라인과 맨 위 칸(회의 정리)을, 안건은 제목과 안건 요약을 봅니다. 등급은 사용자 행동으로
정의합니다(5 = 회의록을 더 열지 않는다). 영어 축에만 옮겨 지시문은 `resources/en/understanding/` 에 있습니다.

답을 못 받았거나 모양이 틀린 물음은 빠짐으로 셉니다. 빠진 판정을 분모에서 조용히 빼면 값이 부풉니다.
"""

import asyncio
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.models.families import Ask, Family
from benchmarks.grading.models.rubric import judge_resources
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.outputs import region_result
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.domain.value_objects.language import Language

__all__ = ["UnderstandingOutcome", "judge_folder_understanding"]

_GRADE = {"type": "string", "enum": ["1", "2", "3", "4", "5"]}
_MEETING_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["core", "grade", "obscured", "reason"],
    "properties": {
        "core": {"type": "string"},
        "grade": _GRADE,
        "obscured": {"type": "boolean"},
        "reason": {"type": "string"},
    },
}
_NOTHING = "(none)"
_ASKED_PER_FAMILY = 2
"""계열마다 회의 물음 하나와 안건 물음 하나입니다."""


class _MeetingAnswer(BaseModel):
    core: str
    grade: Literal["1", "2", "3", "4", "5"]
    obscured: bool
    reason: str


class _AgendaAnswer(BaseModel):
    agenda: str
    core: str
    grade: Literal["1", "2", "3", "4", "5"]
    reason: str


@dataclass(frozen=True, slots=True)
class UnderstandingOutcome:
    meetings: int
    missing: int


@dataclass(frozen=True, slots=True)
class _Prompts:
    system: str
    meeting: str
    agenda: str

    @classmethod
    def load(cls) -> "_Prompts":
        folder = judge_resources(Language.EN) / "understanding"
        system, meeting, agenda = (
            (folder / f"{name}.md").read_text("utf-8") for name in ("system", "meeting", "agenda")
        )
        return cls(system, meeting, agenda)


async def judge_folder_understanding(
    folder: Path, rows: Iterable[Row], cases: Mapping[str, MeetingCase], ask: Ask
) -> UnderstandingOutcome:
    """요약이 있는 회의마다 판정합니다. 한 회의의 실패는 그 회의의 빠짐으로 남고 다음 회의로 갑니다."""
    prompts = _Prompts.load()
    targets = [row for row in rows if region_result(row, AnalysisRegion.SUMMARY) is not None]
    lines = await asyncio.gather(*(_judge_row(ask, prompts, row, cases) for row in targets))
    path = ExperimentFolder(folder).understanding
    path.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), "utf-8")
    return UnderstandingOutcome(len(lines), sum(line["missing"] for line in lines))


async def _judge_row(
    ask: Ask, prompts: _Prompts, row: Row, cases: Mapping[str, MeetingCase]
) -> dict[str, Any]:
    head = {"condition": row["condition"], "case_id": row["case_id"]}
    try:
        inputs = cases[row["case_id"]].inputs
        result = region_result(row, AnalysisRegion.SUMMARY) or {}
        meeting = prompts.meeting.format(
            proposals=_proposals(inputs),
            transcript=_transcript(inputs),
            headline=result.get("headline") or _NOTHING,
            abstract=result.get("abstract") or _NOTHING,
        )
        sections = result.get("sections") or []
        agenda = prompts.agenda.format(agendas=_agendas(inputs, sections))
    except Exception as error:  # noqa: BLE001 — 물음을 못 만든 회의도 빠짐으로 남기고 계속합니다
        return head | {"error": type(error).__name__, "missing": _ASKED_PER_FAMILY * len(Family)}
    answers = await asyncio.gather(
        *(
            _judge_family(ask, prompts.system, family, meeting, agenda, len(sections))
            for family in Family
        )
    )
    missing = sum(answer[key] is None for answer in answers for key in ("meeting", "agendas"))
    return (
        head
        | {family.value: answer for family, answer in zip(Family, answers, strict=True)}
        | {"missing": missing}
    )


async def _judge_family(
    ask: Ask, system: str, family: Family, meeting: str, agenda: str, sections: int
) -> dict[str, Any]:
    """안건이 없으면 안건 물음을 부르지 않습니다. 매길 것이 없는 것이라 빠짐이 아닙니다."""
    if not sections:
        return {"meeting": await _ask_meeting(ask, family, system, meeting), "agendas": []}
    found, agendas = await asyncio.gather(
        _ask_meeting(ask, family, system, meeting),
        _ask_agendas(ask, family, system, agenda, sections),
    )
    return {"meeting": found, "agendas": agendas}


async def _ask_meeting(ask: Ask, family: Family, system: str, human: str) -> dict[str, Any] | None:
    try:
        answer = _MeetingAnswer.model_validate(await ask(family, system, human, _MEETING_SCHEMA))
    except Exception:  # noqa: BLE001 — 호출 실패와 모양이 틀린 답 모두 빠짐입니다
        return None
    return answer.model_dump() | {"grade": int(answer.grade)}


async def _ask_agendas(
    ask: Ask, family: Family, system: str, human: str, sections: int
) -> list[dict[str, Any]] | None:
    """안건마다 정확히 한 번씩 매긴 답만 받습니다. 빠지거나 겹친 안건이 있으면 답 전체가 빠짐입니다."""
    labels = [f"A{n}" for n in range(1, sections + 1)]
    try:
        raw = await ask(family, system, human, _agenda_schema(labels))
        listed = [_AgendaAnswer.model_validate(item) for item in raw["agendas"]]
    except Exception:  # noqa: BLE001 — 호출 실패와 모양이 틀린 답 모두 빠짐입니다
        return None
    if sorted(item.agenda for item in listed) != labels:
        return None
    ordered = sorted(listed, key=lambda item: labels.index(item.agenda))
    return [item.model_dump() | {"grade": int(item.grade)} for item in ordered]


def _agenda_schema(labels: list[str]) -> dict[str, Any]:
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["agenda", "core", "grade", "reason"],
        "properties": {
            "agenda": {"type": "string", "enum": labels},
            "core": {"type": "string"},
            "grade": _GRADE,
            "reason": {"type": "string"},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["agendas"],
        "properties": {"agendas": {"type": "array", "items": item}},
    }


def _proposals(inputs: MeetingInputDto) -> str:
    return "\n".join(f"- ({item.kind.value}) {item.content}" for item in inputs.proposals)


def _transcript(inputs: MeetingInputDto) -> str:
    lines = sorted(inputs.utterances, key=lambda line: line.sequence)
    return "\n".join(f"#{line.sequence} {line.speaker_id or '?'}: {line.text}" for line in lines)


def _agendas(inputs: MeetingInputDto, sections: list[dict[str, Any]]) -> str:
    """회의록 화면처럼 안건마다 제목·안건 요약을 먼저, 그 안건의 명제 카드를 아래에 싣습니다."""
    proposals = {item.reference.id.to_string(): item for item in inputs.proposals}
    blocks = []
    for n, section in enumerate(sections, 1):
        cards = [proposals[str(m["id"])] for m in section["members"] if str(m["id"]) in proposals]
        lines = [
            f"## A{n}. {section['title']}",
            f"Agenda summary: {section.get('summary') or _NOTHING}",
            "[Proposal cards]",
            *(f"- ({card.kind.value}) {card.content}" for card in cards),
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
