"""안건 요약 호출 하나의 출력을 명제로 되돌리고 사용자에게 보일 말로 다듬습니다. 모델 호출은 없습니다.

모델 출력의 틀린 항목(범위 밖 번호, 글이나 근거가 남지 않은 문장)은 그 항목만 버리고 수를 셉니다. 남는
것이 없을 때만 그 단위를 실패시키고 — 범위 밖 번호가 있었으면 `SummaryReferenceError`, 아니면 `ValueError` —
`to_unit_failure` 가 사유를 가립니다. 실패한 해석은 명제를 발화 순으로 늘어놓은 대체 결과로 채웁니다.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaReadingDraftDto,
    AgendaReadingInputDto,
    DecisionSynthesisDraftDto,
    NumberedSentenceDraftDto,
    TopicOverviewDto,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, AgendaUnit
from heymoa.application.dto.meeting_analysis.summary import SummarySentenceDto
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError

__all__ = [
    "AgendaReading",
    "LeadSynthesis",
    "build_fallback_reading",
    "build_reading_input",
    "display_text",
    "to_lead_synthesis",
    "to_reading",
    "to_unit_failure",
    "SummaryReferenceError",
]

_MAX_AGENDA_LINE = 1000
"""안건 한 줄의 글자 상한입니다(server `sections[].summary` maxLength)."""

_PLACEHOLDER_SUBJECT = re.compile(
    r"(?<![가-힣])(?:발화자|화자|상대방|참석자)(?:께서|이|가|은|는|도)?\s+"
)
_INTERNAL_TERMS = {"묶음": "안건", "명제": "논의"}
"""받침이 같은 말로 바꿔 뒤따르는 조사가 그대로 맞게 합니다."""


class SummaryReferenceError(ValueError):
    """모델 출력이 그 호출 입력에 없는 명제 번호를 가리킵니다."""


# 아래 두 타입은 해석·종합 호출을 되돌린 결과 모양이라 함께 둡니다.
@dataclass(frozen=True, slots=True)
class AgendaReading:
    title: str | None
    """모델이 지은 제목입니다. 대체 결과면 None 입니다."""
    description: tuple[SummarySentenceDto, ...]
    conclusions: tuple[SummarySentenceDto, ...]
    open_items: tuple[SummarySentenceDto, ...]
    dropped: int
    """모델 출력에서 버린 근거 번호와 문장 수입니다."""

    @property
    def sentences(self) -> tuple[SummarySentenceDto, ...]:
        return (*self.description, *self.conclusions, *self.open_items)


@dataclass(frozen=True, slots=True)
class LeadSynthesis:
    headline: str
    decisions: tuple[SummarySentenceDto, ...]
    dropped: int
    agenda_lines: Mapping[int, str] = field(default_factory=dict)
    """안건 순번(1 기반)마다 한 줄 요약입니다. 종합이 내지 않은 안건은 없습니다."""


def build_reading_input(
    inputs: MeetingInputDto, agendas: Agendas, unit: AgendaUnit
) -> AgendaReadingInputDto:
    """처리 단위 하나의 해석 입력입니다."""
    return AgendaReadingInputDto(inputs, tuple(agendas.proposals[r] for r in unit.proposals))


def to_reading(draft: AgendaReadingDraftDto, unit: AgendaUnit) -> AgendaReading:
    """해석 초안의 번호를 그 단위의 명제로 되돌립니다. 남는 문장이 하나도 없으면 거절합니다."""
    refs = unit.proposals
    (description, a), (conclusions, b), (open_items, c) = (
        _resolve(section, refs)
        for section in (draft.description, draft.conclusions, draft.open_items)
    )
    reading = AgendaReading(
        display_text(draft.title) or None, description, conclusions, open_items, a + b + c
    )
    if not reading.sentences:
        raise _nothing_left((*draft.description, *draft.conclusions, *draft.open_items), refs)
    return reading


def build_fallback_reading(agendas: Agendas, unit: AgendaUnit) -> AgendaReading:
    """명제를 발화 순으로 늘어놓습니다."""
    listed = tuple(SummarySentenceDto(agendas.proposals[r].content, (r,)) for r in unit.proposals)
    return AgendaReading(None, listed, (), (), 0)


def to_lead_synthesis(
    draft: DecisionSynthesisDraftDto,
    candidates: tuple[MeetingProposalDto, ...],
    topics: tuple[TopicOverviewDto, ...] = (),
) -> LeadSynthesis:
    """종합 초안의 근거 번호를 회의 결정 후보 명제로 되돌립니다. 낸 결정이 모두 버려지면 거절합니다.

    안건 한 줄은 주제 번호를 안건 순번으로 옮깁니다. 범위 밖 번호·같은 주제의 둘째 줄·빈 줄·상한을 넘는 줄은
    그 줄만 버립니다 — 한 줄 때문에 회의 한 문장과 결정까지 잃지 않게 하려는 것입니다.
    """
    refs = tuple(p.reference for p in candidates)
    decisions, dropped = _resolve(draft.decisions, refs)
    if draft.decisions and not decisions:
        raise _nothing_left(draft.decisions, refs)
    return LeadSynthesis(
        display_text(draft.headline), decisions, dropped, _agenda_lines(draft, topics)
    )


def _agenda_lines(
    draft: DecisionSynthesisDraftDto, topics: tuple[TopicOverviewDto, ...]
) -> dict[int, str]:
    lines: dict[int, str] = {}
    for line in draft.topic_lines:
        if not 1 <= line.topic <= len(topics):
            continue
        agenda = topics[line.topic - 1].agenda
        shown = display_text(line.text)
        if shown and len(shown) <= _MAX_AGENDA_LINE and agenda not in lines:
            lines[agenda] = shown
    return lines


def to_unit_failure(error: Exception) -> UnitFailure:
    """단위를 대체 결과로 채우게 한 예외를 사유로 옮깁니다."""
    if isinstance(error, TimeoutError):
        return UnitFailure.TIMEOUT
    if isinstance(error, MeetingInputTooLargeError):
        return UnitFailure.INPUT_TOO_LARGE
    if isinstance(error, SummaryReferenceError):
        return UnitFailure.REFERENCE_OUT_OF_RANGE
    if isinstance(error, ValueError):
        return UnitFailure.INVALID_OUTPUT
    return UnitFailure.FAILED


def _resolve(
    drafts: tuple[NumberedSentenceDraftDto, ...], refs: tuple[ProposalReferenceDto, ...]
) -> tuple[tuple[SummarySentenceDto, ...], int]:
    """모델 번호를 명제로 되돌립니다. 범위 밖 번호와 글이나 근거가 남지 않은 문장은 버리고 그 수를 셉니다."""
    kept: list[SummarySentenceDto] = []
    dropped = 0
    for draft in drafts:
        inside = tuple(refs[n - 1] for n in draft.proposals if 1 <= n <= len(refs))
        dropped += len(draft.proposals) - len(inside)
        text = display_text(draft.text)
        if text and inside:
            kept.append(SummarySentenceDto(text, inside))
        else:
            dropped += 1
    return tuple(kept), dropped


def _nothing_left(
    drafts: tuple[NumberedSentenceDraftDto, ...], refs: tuple[ProposalReferenceDto, ...]
) -> ValueError:
    """남는 문장이 없을 때의 거절입니다. 범위 밖 번호가 있었으면 참조 범위 위반으로 가립니다."""
    if any(not 1 <= n <= len(refs) for d in drafts for n in d.proposals):
        return SummaryReferenceError("모델 출력이 입력에 없는 명제 번호만 가리킵니다")
    return ValueError("모델 출력에 글과 근거를 갖춘 문장이 없습니다")


def display_text(text: str) -> str:
    """사용자에게 보이는 글에서 대체 주어를 지우고 내부 용어를 사용자 말로 바꿉니다."""
    shown = _PLACEHOLDER_SUBJECT.sub("", text)
    for term, word in _INTERNAL_TERMS.items():
        shown = shown.replace(term, word)
    return " ".join(shown.split())
