"""안건 경계·안건 해석·결정 종합·조각 결론 대조의 입력 렌더와 구조화 출력입니다.

명제는 입력에 실린 순서의 번호로 부릅니다. 경계·해석은 `P1`, 종합은 `D1`, 대조는 결론을 `C1` 로 부릅니다. 스키마는 그 호출의
입력 번호만 enum 으로 받아 입력에 없는 번호를 낼 길을 막습니다. 출력은 번호를 숫자로만 옮기고, 명제로
되돌리는 것은 application 이 합니다. enum 필드에 `Field(description=…)` 을 달지 않습니다
(`outputs/meeting.py` 와 같은 이유). 네 호출이 같은 번호 규칙을 나눠 써서 한 파일에 둡니다.
"""

import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, create_model

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaDraftDto,
    AgendaReadingDraftDto,
    AgendaReadingInputDto,
    ConclusionChangeDraftDto,
    DecisionSynthesisDraftDto,
    DecisionSynthesisInputDto,
    NumberedSentenceDraftDto,
    ReconciliationDraftDto,
    ReconciliationInputDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto

__all__ = [
    "reading_output",
    "reconciliation_output",
    "render_reading",
    "render_reconciliation",
    "render_segmentation",
    "render_synthesis",
    "segmentation_output",
    "synthesis_output",
]

STRICT = ConfigDict(extra="forbid")

_LABELS = re.compile(r"\s*[\(\[]?\b[PD]\d+(?:\s*[,·/]\s*[PD]\d+)*\b[\)\]]?")
_CONCLUSION_LABELS = re.compile(r"\s*[\(\[]?\bC\d+(?:\s*[,·/]\s*C\d+)*\b[\)\]]?")
_READING = "P"
_SYNTHESIS = "D"
_RECONCILIATION = "C"


def _strip_labels(text: str) -> str:
    """사용자에게 보이는 글에 새어 나온 명제 번호(`(P1, P2)`·`D3`)를 지웁니다. 근거는 따로 담깁니다."""
    return " ".join(_LABELS.sub("", text).split())


def _strip_conclusion_labels(text: str) -> str:
    """대조 경위에 새어 나온 결론 번호(`C1`)를 지웁니다. 대조 출력에만 씁니다."""
    return " ".join(_CONCLUSION_LABELS.sub("", text).split())


def _number(label: str) -> int:
    return int(label[1:])


class AgendaStartOutput(BaseModel):
    """안건 하나입니다. start 는 안건이 시작하는 명제 번호, title 은 안건 제목입니다."""

    model_config = STRICT
    start: StrictStr
    title: StrictStr


class SegmentationOutput(BaseModel):
    """회의를 안건 단위의 연속 구간으로 나눈 것입니다. 첫 안건은 P1 에서 시작합니다."""

    model_config = STRICT
    agendas: list[AgendaStartOutput]

    def to_drafts(self) -> tuple[AgendaDraftDto, ...]:
        return tuple(AgendaDraftDto(_number(a.start), _strip_labels(a.title)) for a in self.agendas)


class SentenceOutput(BaseModel):
    """사람이 읽을 문장 하나와 그 근거 명제 번호입니다."""

    model_config = STRICT
    text: StrictStr
    proposals: list[StrictStr]

    def to_draft(self) -> NumberedSentenceDraftDto:
        numbers = tuple(dict.fromkeys(_number(label) for label in self.proposals))
        return NumberedSentenceDraftDto(_strip_labels(self.text), numbers)


class ReadingOutput(BaseModel):
    """안건 하나의 해석입니다. 결론은 결정과 할 일만, 남은 것은 답이 없는 질문과 닫히지 않은 이슈만입니다."""

    model_config = STRICT
    title: StrictStr
    description: list[SentenceOutput]
    conclusions: list[SentenceOutput]
    open_items: list[SentenceOutput]

    def to_draft(self) -> AgendaReadingDraftDto:
        return AgendaReadingDraftDto(
            _strip_labels(self.title),
            tuple(s.to_draft() for s in self.description),
            tuple(s.to_draft() for s in self.conclusions),
            tuple(s.to_draft() for s in self.open_items),
        )


class SynthesisOutput(BaseModel):
    """회의 제목 한 줄과 최종 결정·할 일 목록입니다. 중요한 것부터 씁니다."""

    model_config = STRICT
    headline: StrictStr
    decisions: list[SentenceOutput]

    def to_draft(self) -> DecisionSynthesisDraftDto:
        return DecisionSynthesisDraftDto(
            _strip_labels(self.headline), tuple(s.to_draft() for s in self.decisions)
        )


class ConclusionChangeOutput(BaseModel):
    """같은 대상에 대한 앞 결론(earlier)이 뒤 결론(later)으로 바뀐 짝입니다. note 는 바뀐 경위 한 문장입니다."""

    model_config = STRICT
    earlier: StrictStr
    later: StrictStr
    note: StrictStr

    def to_draft(self) -> ConclusionChangeDraftDto:
        return ConclusionChangeDraftDto(
            _number(self.earlier), _number(self.later), _strip_conclusion_labels(self.note)
        )


class ReconciliationOutput(BaseModel):
    """같은 안건의 조각 결론 가운데 뒤 결론으로 바뀐 앞 결론의 짝입니다. 없으면 비웁니다."""

    model_config = STRICT
    changes: list[ConclusionChangeOutput]

    def to_draft(self) -> ReconciliationDraftDto:
        return ReconciliationDraftDto(tuple(c.to_draft() for c in self.changes))


def segmentation_output(count: int) -> type[SegmentationOutput]:
    """입력 명제 `count` 개의 번호만 안건 시작으로 받는 출력 모델입니다."""
    start = create_model(
        "AgendaStartOutput", __base__=AgendaStartOutput, start=(_labels(_READING, count), ...)
    )
    return create_model(
        "SegmentationOutput", __base__=SegmentationOutput, agendas=(list[start], ...)
    )


def reading_output(count: int) -> type[ReadingOutput]:
    sentence = create_model(
        "SentenceOutput", __base__=SentenceOutput, proposals=_proposals(_READING, count)
    )
    return create_model(
        "ReadingOutput",
        __base__=ReadingOutput,
        description=(list[sentence], ...),
        conclusions=(list[sentence], ...),
        open_items=(list[sentence], ...),
    )


def synthesis_output(count: int, max_decisions: int) -> type[SynthesisOutput]:
    sentence = create_model(
        "SentenceOutput", __base__=SentenceOutput, proposals=_proposals(_SYNTHESIS, count)
    )
    return create_model(
        "SynthesisOutput",
        __base__=SynthesisOutput,
        decisions=(list[sentence], Field(max_length=max_decisions)),
    )


def reconciliation_output(count: int) -> type[ReconciliationOutput]:
    """입력 결론 `count` 개의 번호만 고르는 출력 모델입니다. 앞뒤 순서는 application 이 봅니다."""
    label = _labels(_RECONCILIATION, count)
    change = create_model(
        "ConclusionChangeOutput",
        __base__=ConclusionChangeOutput,
        earlier=(label, ...),
        later=(label, ...),
    )
    return create_model(
        "ReconciliationOutput", __base__=ReconciliationOutput, changes=(list[change], ...)
    )


def _proposals(prefix: str, count: int) -> tuple[Any, Any]:
    """근거 번호 칸입니다. 입력 번호만 고릅니다. 근거가 빈 문장은 application 이 그 문장만 버립니다."""
    return list.__class_getitem__(_labels(prefix, count)), ...


def _labels(prefix: str, count: int) -> Any:
    """입력 번호만 고를 수 있는 문자열 타입입니다. 스키마에서 enum 이 됩니다."""
    return Literal.__getitem__(tuple(f"{prefix}{n}" for n in range(1, count + 1)))


def render_segmentation(proposals: Sequence[MeetingProposalDto]) -> str:
    return "\n".join(f"P{n} ({p.kind.value}) {p.content}" for n, p in enumerate(proposals, start=1))


def render_reading(inputs: AgendaReadingInputDto) -> str:
    """단위 명제·그 안의 관계·명제가 인용한 발화만 싣습니다."""
    meeting = inputs.meeting
    label = {p.reference: f"P{n}" for n, p in enumerate(inputs.proposals, start=1)}
    cited = {c.segment_id for p in inputs.proposals for c in p.citations}
    shown = [u for u in meeting.utterances if u.id in cited]
    sequence = {u.id: u.sequence for u in shown}
    names = {s.id: s.name for s in meeting.speakers}
    lines = ["[명제]"]
    lines += [
        f"{label[p.reference]} ({p.kind.value}) {p.content}  근거 발화 "
        f"{sorted(sequence[c.segment_id] for c in p.citations if c.segment_id in sequence)}"
        for p in inputs.proposals
    ]
    lines.append("[관계]")
    lines += [f"{label[r.source]} {r.kind.value} {label[r.target]}" for r in inputs.relations]
    lines.append("[근거 발화]")
    lines += [
        f"#{u.sequence} {names.get(u.speaker_id or '') or '?'}: {u.text}"
        for u in sorted(shown, key=lambda u: u.sequence)
    ]
    return "\n".join(lines)


def render_synthesis(inputs: DecisionSynthesisInputDto, max_decisions: int) -> str:
    """결정·할 일을 발화 순 번호로 싣고, 안건 해석의 결론이 있으면 그 번호로 옮겨 적습니다."""
    label = {p.reference: f"D{n}" for n, p in enumerate(inputs.proposals, start=1)}
    lines = [
        f"[도입 결정 상한] {max_decisions}개",
        "[결정·할 일 명제] (번호가 클수록 회의 뒤쪽에서 나왔습니다)",
    ]
    lines += [f"{label[p.reference]} ({p.kind.value}) {p.content}" for p in inputs.proposals]
    if inputs.conclusions:
        lines.append("[주제별 결론]")
        lines += [
            f"- {s.text} {[label[p] for p in s.proposals if p in label]}"
            for s in inputs.conclusions
        ]
    return "\n".join(lines)


def render_reconciliation(inputs: ReconciliationInputDto) -> str:
    """조각마다 결론을 싣고 번호는 조각을 건너 이어 붙입니다. 번호가 클수록 회의 뒤쪽입니다."""
    lines: list[str] = []
    number = 0
    for index, piece in enumerate(inputs.pieces, start=1):
        lines.append(f"[조각 {index}]")
        for sentence in piece:
            number += 1
            lines.append(f"{_RECONCILIATION}{number} {sentence.text}")
    return "\n".join(lines)
