"""안건 핵심과 회의 정리의 모델 호출이 주고받는 값입니다. 근거 번호는 application에서 되돌립니다."""

from dataclasses import dataclass

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "AgendaProseDraftDto",
    "MeetingOverviewDraftDto",
    "MeetingOverviewInputDto",
    "OverviewAgendaDto",
    "OverviewProposalDto",
]


@dataclass(frozen=True, slots=True)
class AgendaProseDraftDto:
    title: str
    summary: str
    proposals: tuple[int, ...]
    """그 호출 입력 명제의 1 기반 번호입니다."""


@dataclass(frozen=True, slots=True)
class OverviewProposalDto:
    kind: ProposalKind
    content: str


@dataclass(frozen=True, slots=True)
class OverviewAgendaDto:
    ordinal: int
    title: str
    summary: str | None
    decisions: tuple[OverviewProposalDto, ...]
    """이 안건의 결정·할 일 본문입니다."""
    open_items: tuple[OverviewProposalDto, ...]
    """아직 답이 없거나 닫히지 않은 질문·이슈 본문입니다."""


@dataclass(frozen=True, slots=True)
class MeetingOverviewInputDto:
    agendas: tuple[OverviewAgendaDto, ...]


@dataclass(frozen=True, slots=True)
class MeetingOverviewDraftDto:
    headline: str
    abstract: str
