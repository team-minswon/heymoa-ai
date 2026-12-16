"""안건 해석의 근거를 확인하고 회의 정리 입력과 SUMMARY 를 조립합니다."""

from collections.abc import Sequence

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
    OverviewAgendaDto,
    OverviewProposalDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas
from heymoa.application.dto.meeting_analysis.summary import AgendaSectionDto, SummaryResultDto
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import (
    SummaryReferenceError,
    display_text,
)
from heymoa.domain.value_objects.proposals.meeting_summary import CONCLUSION_KINDS
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus

__all__ = ["build_fallback_section", "build_overview_input", "build_section", "build_summary"]

_SECTION_TEXT_LIMIT = 1000
"""server의 sections[].title·summary maxLength입니다."""
_FALLBACK_TITLE_CHARACTERS = 30
"""기존 요약이 명제 본문에서 대체 제목을 고르던 표시 길이입니다."""


def build_section(
    agendas: Agendas, ordinal: int, draft: AgendaProseDraftDto
) -> tuple[AgendaSectionDto, int]:
    segment = agendas.segments[ordinal - 1]
    valid = [number for number in draft.proposals if 1 <= number <= len(segment.proposals)]
    if not valid:
        if draft.proposals:
            raise SummaryReferenceError("안건 요약의 근거가 모두 입력 범위를 벗어났습니다")
        raise ValueError("안건 요약의 근거가 없습니다")
    text = display_text(draft.summary)
    title = segment.title or display_text(draft.title)
    if not text or len(text) > _SECTION_TEXT_LIMIT or len(title) > _SECTION_TEXT_LIMIT:
        raise ValueError("안건 요약의 내용이나 길이가 올바르지 않습니다")
    return _section(agendas, ordinal, title, text), len(draft.proposals) - len(valid)


def build_fallback_section(agendas: Agendas, ordinal: int, untitled: str) -> AgendaSectionDto:
    """생성하지 못한 안건의 대체 정리를 만듭니다. 제목은 확정 제목이나 첫 명제에서 고릅니다.

    Args:
        untitled: 고를 제목이 없을 때 쓰는 회의 언어의 제목입니다(`안건 3`).
    """
    segment = agendas.segments[ordinal - 1]
    title = segment.title
    if title:
        return _section(agendas, ordinal, title, None)
    if segment.proposals:
        title = agendas.proposals[segment.proposals[0]].content[:_FALLBACK_TITLE_CHARACTERS]
    return _section(agendas, ordinal, display_text(title or "") or untitled, None)


def _section(agendas: Agendas, ordinal: int, title: str, text: str | None) -> AgendaSectionDto:
    segment = agendas.segments[ordinal - 1]
    return AgendaSectionDto(
        ordinal,
        segment.agenda_id,
        segment.ref,
        title,
        segment.completed,
        segment.proposals,
        (),
        (),
        (),
        text,
    )


def build_overview_input(
    inputs: MeetingInputDto, sections: Sequence[AgendaSectionDto]
) -> MeetingOverviewInputDto:
    proposals = {proposal.reference: proposal for proposal in inputs.current_items}
    answered = {
        proposal.resolves for proposal in inputs.current_items if proposal.resolves is not None
    }
    return MeetingOverviewInputDto(
        tuple(
            _build_overview_agenda(
                section, tuple(proposals[reference] for reference in section.members), answered
            )
            for section in sections
            if section.members
        )
    )


def _build_overview_agenda(
    section: AgendaSectionDto,
    members: Sequence[MeetingProposalDto],
    answered: set[ProposalReferenceDto],
) -> OverviewAgendaDto:
    decisions = tuple(
        OverviewProposalDto(item.kind, item.content)
        for item in members
        if item.kind in CONCLUSION_KINDS
    )
    open_items = tuple(
        OverviewProposalDto(item.kind, item.content)
        for item in members
        if item.kind in (ProposalKind.QUESTION, ProposalKind.ISSUE)
        and item.status is ProposalStatus.OPEN
        and item.reference not in answered
    )
    return OverviewAgendaDto(section.ordinal, section.title, section.summary, decisions, open_items)


def build_summary(
    sections: tuple[AgendaSectionDto, ...], overview: MeetingOverviewDraftDto | None, as_of: int
) -> SummaryResultDto:
    headline = (
        overview.headline if overview is not None else (sections[0].title if sections else None)
    )
    return SummaryResultDto(
        headline,
        (),
        sections,
        as_of_sequence=as_of,
        abstract=overview.abstract if overview is not None else None,
    )
