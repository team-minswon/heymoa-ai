"""회의 간 연결이 읽는 앞선 회의와, 판정이 내는 연결입니다.

앞선 노트는 판정의 비교 대상일 뿐이라 불변식을 값 하나 안쪽으로만 둡니다. 노트를 넘는 참조가
어긋났다고 이번 회의의 분석 전체를 거절하지 않기 위해서입니다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import MeetingSpeakerDto, ProposalReferenceDto
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_link import LinkAnswer, LinkCondition, LinkFate
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "AgendaLinkDraftDto",
    "AgendaLinkHereDto",
    "AgendaLinkDto",
    "AgendaLinkInputDto",
    "AgendaSketchDto",
    "LinkAnswerDraftDto",
    "LinkCandidateInputDto",
    "LinkCandidateProposalDto",
    "LinkEvidenceDto",
    "LinkHypothesisDraftDto",
    "LinkHypothesisDto",
    "LinkVerifyInputDto",
    "MeetingLinkDto",
    "PastItemDto",
    "PriorAgendaDto",
    "PriorAgendaLinkDto",
    "PriorEvidenceDto",
    "PriorNoteDto",
    "PriorProposalDto",
]


@dataclass(frozen=True, slots=True)
class PriorEvidenceDto:
    sequence: int
    speaker_id: str | None
    """그 노트 안에서만 뜻이 있는 화자 라벨입니다. 노트를 넘어 같은 사람인지는 이름으로 봅니다."""
    text: str


@dataclass(frozen=True, slots=True)
class PriorProposalDto:
    reference: ProposalReferenceDto
    kind: ProposalKind
    content: str
    status: ProposalStatus
    evidence: tuple[PriorEvidenceDto, ...]
    task_status: TaskStatus | None = None

    def __post_init__(self) -> None:
        if self.task_status is not None and self.kind is not ProposalKind.ACTION_ITEM:
            raise ValueError("업무 상태는 할 일에만 둡니다")


@dataclass(frozen=True, slots=True)
class PriorAgendaLinkDto:
    note_id: Tsid
    agenda_id: Tsid


@dataclass(frozen=True, slots=True)
class PriorAgendaDto:
    id: Tsid
    title: str
    completed: bool
    proposal_ids: tuple[Tsid, ...]
    description: tuple[str, ...]
    conclusions: tuple[str, ...]
    open_items: tuple[str, ...]
    previous: PriorAgendaLinkDto | None = None


@dataclass(frozen=True, slots=True)
class PriorNoteDto:
    """같은 프로젝트에서 이번보다 먼저 시작해 끝난 노트입니다."""

    note_id: Tsid
    started_at: datetime
    speakers: tuple[MeetingSpeakerDto, ...]
    agendas: tuple[PriorAgendaDto, ...]
    """안건 행이 없는 옛 노트는 비어 있고, 그 노트와는 안건 이어짐만 빠집니다."""
    proposals: tuple[PriorProposalDto, ...]


@dataclass(frozen=True, slots=True)
class MeetingLinkDto:
    """이번 명제에서 같은·이전 회의 명제 또는 승격 항목으로 향하는 관계입니다."""

    source: ProposalReferenceDto
    target_note_id: Tsid | None
    target: ProposalReferenceDto | ApprovedReferenceDto
    fate: LinkFate
    evidence_sequences: tuple[int, ...]
    """이번 노트 발화 sequence 입니다."""
    reason: str

    def __post_init__(self) -> None:
        if not self.fate.is_strong() and self.fate not in (LinkFate.SUCCEEDS, LinkFate.COMPLETES):
            raise ValueError("강한 관계와 이어짐만 연결로 만들 수 있습니다")
        if (self.target_note_id is None) != isinstance(self.target, ApprovedReferenceDto):
            raise ValueError("회의 명제에는 노트 참조가 필요하고 승격 항목에는 두지 않습니다")


@dataclass(frozen=True, slots=True)
class AgendaLinkDto:
    """이번 안건이 이어받는 같은·이전 회의의 바로 앞 안건입니다.

    이번 안건은 확정된 id 나, 아직 id 가 없는 같은 요청의 새 안건 ref 중 정확히 하나로 가리킵니다.
    """

    target_note_id: Tsid
    target_agenda_id: Tsid | None
    source_agenda_id: Tsid | None = None
    source_ref: str | None = None
    target_ref: str | None = None

    def __post_init__(self) -> None:
        if (self.source_agenda_id is None) == (self.source_ref is None):
            raise ValueError("이번 안건은 id 와 ref 중 하나로만 가리킵니다")
        if (self.target_agenda_id is None) == (self.target_ref is None):
            raise ValueError("앞선 안건은 id 와 ref 중 하나로만 가리킵니다")


@dataclass(frozen=True, slots=True)
class LinkEvidenceDto:
    """모델에 보일 근거 발화 한 줄입니다. 화자는 이름을 알면 이름, 아니면 None 입니다."""

    sequence: int
    speaker: str | None
    text: str


@dataclass(frozen=True, slots=True)
class PastItemDto:
    """앞선 노트의 명제 하나입니다. 후보·검증 입력과 연결의 도착점이 이것을 씁니다."""

    note_id: Tsid
    started_at: datetime
    reference: ProposalReferenceDto
    kind: ProposalKind
    content: str
    evidence: tuple[LinkEvidenceDto, ...]


@dataclass(frozen=True, slots=True)
class LinkCandidateProposalDto:
    reference: ProposalReferenceDto
    kind: ProposalKind
    content: str
    evidence: tuple[LinkEvidenceDto, ...]
    candidates: tuple[int, ...]
    """입력의 앞선 항목 목록에서 이 명제에 보일 항목의 0 기반 위치입니다."""


@dataclass(frozen=True, slots=True)
class LinkCandidateInputDto:
    proposals: tuple[LinkCandidateProposalDto, ...]
    past: tuple[PastItemDto, ...]


@dataclass(frozen=True, slots=True)
class LinkHypothesisDraftDto:
    """후보 단계의 가설입니다. 번호는 0 기반 위치이고, 이어지는 항목이 없으면 `past` 가 None 입니다."""

    proposal: int
    past: int | None
    fate: LinkFate
    reason: str


@dataclass(frozen=True, slots=True)
class LinkHypothesisDto:
    proposal: LinkCandidateProposalDto
    past: PastItemDto
    fate: LinkFate


@dataclass(frozen=True, slots=True)
class LinkVerifyInputDto:
    hypotheses: tuple[LinkHypothesisDto, ...]


@dataclass(frozen=True, slots=True)
class LinkAnswerDraftDto:
    hypothesis: int
    """입력 가설의 0 기반 위치입니다."""
    answers: Mapping[LinkCondition, LinkAnswer]
    reason: str


@dataclass(frozen=True, slots=True)
class AgendaSketchDto:
    """안건 이어짐 판정에 보일 안건 하나입니다. 소속 명제 본문을 요약 줄로 씁니다."""

    title: str
    lines: tuple[str, ...]
    conclusions: tuple[str, ...] = ()
    open_items: tuple[str, ...] = ()
    meeting_order: int = 0
    ordinal: int = 0
    started_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AgendaLinkHereDto:
    """이번 회의 안건 하나와, 묶음의 앞선 안건 목록에서 이 안건에 보일 후보의 0 기반 위치입니다."""

    sketch: AgendaSketchDto
    candidates: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class AgendaLinkInputDto:
    """이번 회의 안건 여럿을 한 호출에 묶습니다. 앞선 안건은 한 번씩만 싣고 번호로 가리킵니다."""

    heres: tuple[AgendaLinkHereDto, ...]
    pool: tuple[AgendaSketchDto, ...]
    chains: tuple[tuple[int, ...], ...] = ()
    """후보 풀의 0 기반 위치로 적은 알려진 사슬입니다. 오래된 단계부터 놓습니다."""


@dataclass(frozen=True, slots=True)
class AgendaLinkDraftDto:
    here: int
    """입력 이번 안건의 0 기반 위치입니다."""
    candidate: int
    """입력 앞선 안건 목록의 0 기반 위치입니다."""
    linked: bool
    earlier: bool = False
    """같은 줄기지만 바로 앞보다 이른 단계입니다. 둘 다 거짓이면 무관입니다."""

    def __post_init__(self) -> None:
        if self.linked and self.earlier:
            raise ValueError("한 후보를 바로 앞 단계와 이른 단계로 동시에 둘 수 없습니다")
