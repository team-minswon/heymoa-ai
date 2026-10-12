"""회의 간 연결이 읽는 앞선 회의입니다.

앞선 노트는 판정의 비교 대상일 뿐이라 불변식을 값 하나 안쪽으로만 둡니다. 노트를 넘는 참조가
어긋났다고 이번 회의의 분석 전체를 거절하지 않기 위해서입니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import MeetingSpeakerDto, ProposalReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus

__all__ = ["PriorAgendaDto", "PriorEvidenceDto", "PriorNoteDto", "PriorProposalDto"]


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
