"""회의 간 연결이 읽는 앞선 회의와, 판정이 내는 연결입니다.

앞선 노트는 판정의 비교 대상일 뿐이라 불변식을 값 하나 안쪽으로만 둡니다. 노트를 넘는 참조가
어긋났다고 이번 회의의 분석 전체를 거절하지 않기 위해서입니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import MeetingSpeakerDto, ProposalReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus

__all__ = [
    "AgendaLinkDto",
    "MeetingLinkDto",
    "PriorAgendaDto",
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


@dataclass(frozen=True, slots=True)
class PriorAgendaDto:
    id: Tsid
    title: str
    completed: bool
    proposal_ids: tuple[Tsid, ...]
    description: tuple[str, ...]
    conclusions: tuple[str, ...]
    open_items: tuple[str, ...]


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
    """이번 노트 명제 → 앞선 노트 명제. 화면에 내는 관계(바꿈·닫음)만 만들 수 있습니다."""

    source: ProposalReferenceDto
    target_note_id: Tsid
    target: ProposalReferenceDto
    fate: LinkFate
    evidence_sequences: tuple[int, ...]
    """이번 노트 발화 sequence 입니다."""
    reason: str

    def __post_init__(self) -> None:
        if not self.fate.is_shown():
            raise ValueError("화면에 내지 않는 관계는 연결로 만들지 않습니다")


@dataclass(frozen=True, slots=True)
class AgendaLinkDto:
    """이번 노트 안건 → 앞선 노트 안건(이어짐 한 갈래).

    이번 안건은 확정된 id 나, 아직 id 가 없는 같은 요청의 새 안건 ref 중 정확히 하나로 가리킵니다.
    """

    target_note_id: Tsid
    target_agenda_id: Tsid
    source_agenda_id: Tsid | None = None
    source_ref: str | None = None

    def __post_init__(self) -> None:
        if (self.source_agenda_id is None) == (self.source_ref is None):
            raise ValueError("이번 안건은 id 와 ref 중 하나로만 가리킵니다")
