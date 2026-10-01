"""안건 요약 호출 하나의 출력을 명제로 되돌리고 사용자에게 보일 말로 다듬습니다. 모델 호출은 없습니다.

모델 번호가 입력 범위 밖이면 `ReferenceRangeError`, 문장이 비었으면 `ValueError` 로 그 단위를 실패시키고
`to_unit_failure` 가 사유를 가릅니다. 실패한 해석은 명제를 발화 순으로 늘어놓은 대체 결과로 채웁니다.
"""

import re
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaDraft,
    AgendaReadingDraft,
    AgendaReadingInput,
    DecisionSynthesisDraft,
    NumberedSentenceDraft,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingProposal,
    ProposalReference,
)
from heymoa.application.dto.meeting_analysis.summary import SummarySentence
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.application.services.meeting_agendas import Agendas, AgendaUnit

__all__ = [
    "AgendaReading",
    "LeadSynthesis",
    "ReferenceRangeError",
    "build_reading_input",
    "display_text",
    "fallback_reading",
    "to_lead_synthesis",
    "to_reading",
    "to_unit_failure",
    "validate_agenda_starts",
]

_PLACEHOLDER_SUBJECT = re.compile(r"(?<![가-힣])(?:발화자|화자|상대방)(?:께서|이|가|은|는|도)?\s+")
_INTERNAL_TERMS = {"묶음": "안건", "명제": "논의"}
"""받침이 같은 말로 바꿔 뒤따르는 조사가 그대로 맞게 합니다."""


class ReferenceRangeError(ValueError):
    """모델 출력이 그 호출 입력에 없는 명제 번호를 가리킵니다."""


# 아래 두 타입은 해석·종합 호출을 되돌린 결과 모양이라 함께 둡니다.
@dataclass(frozen=True, slots=True)
class AgendaReading:
    title: str | None
    """모델이 지은 제목입니다. 대체 결과면 None 입니다."""
    description: tuple[SummarySentence, ...]
    conclusions: tuple[SummarySentence, ...]
    open_items: tuple[SummarySentence, ...]

    @property
    def sentences(self) -> tuple[SummarySentence, ...]:
        return (*self.description, *self.conclusions, *self.open_items)


@dataclass(frozen=True, slots=True)
class LeadSynthesis:
    headline: str
    decisions: tuple[SummarySentence, ...]


def validate_agenda_starts(drafts: tuple[AgendaDraft, ...], count: int) -> tuple[AgendaDraft, ...]:
    """명제 `count` 개에 받은 안건 시작 번호를 확인합니다. 빈 경계와 범위 밖 번호는 거절합니다."""
    if not drafts:
        raise ValueError("안건 경계가 비었습니다")
    if any(not 1 <= d.start <= count for d in drafts):
        raise ReferenceRangeError("안건 경계가 입력에 없는 명제 번호를 가리킵니다")
    return drafts


def build_reading_input(
    inputs: MeetingInput, agendas: Agendas, unit: AgendaUnit
) -> AgendaReadingInput:
    """처리 단위 하나의 해석 입력입니다. 관계는 두 끝이 그 단위 안에 있는 것만 싣습니다."""
    proposals = _proposals(inputs)
    inside = set(unit.proposals)
    cluster = agendas.clustering.clusters[unit.agenda - 1]
    relations = tuple(r for r in cluster.relations if r.source in inside and r.target in inside)
    return AgendaReadingInput(inputs, tuple(proposals[r] for r in unit.proposals), relations)


def to_reading(draft: AgendaReadingDraft, unit: AgendaUnit) -> AgendaReading:
    """해석 초안의 번호를 그 단위의 명제로 되돌립니다. 문장이 하나도 없으면 거절합니다."""
    refs = unit.proposals
    reading = AgendaReading(
        display_text(draft.title) or None,
        _resolve(draft.description, refs),
        _resolve(draft.conclusions, refs),
        _resolve(draft.open_items, refs),
    )
    if not reading.sentences:
        raise ValueError("안건 해석에 문장이 없습니다")
    return reading


def fallback_reading(inputs: MeetingInput, unit: AgendaUnit) -> AgendaReading:
    """명제를 발화 순으로 늘어놓습니다."""
    proposals = _proposals(inputs)
    listed = tuple(SummarySentence(proposals[r].content, (r,), ()) for r in unit.proposals)
    return AgendaReading(None, listed, (), ())


def to_lead_synthesis(
    draft: DecisionSynthesisDraft, candidates: tuple[MeetingProposal, ...]
) -> LeadSynthesis:
    """종합 초안의 근거 번호를 도입 후보 명제로 되돌립니다."""
    refs = tuple(p.reference for p in candidates)
    return LeadSynthesis(display_text(draft.headline), _resolve(draft.decisions, refs))


def to_unit_failure(error: Exception) -> UnitFailure:
    """단위를 대체 결과로 채우게 한 예외를 사유로 옮깁니다."""
    if isinstance(error, TimeoutError):
        return UnitFailure.TIMEOUT
    if isinstance(error, MeetingInputTooLargeError):
        return UnitFailure.INPUT_TOO_LARGE
    if isinstance(error, ReferenceRangeError):
        return UnitFailure.REFERENCE_OUT_OF_RANGE
    if isinstance(error, ValueError):
        return UnitFailure.INVALID_OUTPUT
    return UnitFailure.FAILED


def _proposals(inputs: MeetingInput) -> dict[ProposalReference, MeetingProposal]:
    return {p.reference: p for p in inputs.current_items}


def _resolve(
    drafts: tuple[NumberedSentenceDraft, ...], refs: tuple[ProposalReference, ...]
) -> tuple[SummarySentence, ...]:
    """모델 번호를 명제로 되돌립니다. 문장이 비었거나 근거가 없으면 `SummarySentence` 가 거절합니다."""
    if any(not 1 <= n <= len(refs) for d in drafts for n in d.proposals):
        raise ReferenceRangeError("모델 출력이 입력에 없는 명제 번호를 가리킵니다")
    return tuple(
        SummarySentence(display_text(d.text), tuple(refs[n - 1] for n in d.proposals), ())
        for d in drafts
    )


def display_text(text: str) -> str:
    """사용자에게 보이는 글에서 대체 주어를 지우고 내부 용어를 사용자 말로 바꿉니다."""
    shown = _PLACEHOLDER_SUBJECT.sub("", text)
    for term, word in _INTERNAL_TERMS.items():
        shown = shown.replace(term, word)
    return " ".join(shown.split())
