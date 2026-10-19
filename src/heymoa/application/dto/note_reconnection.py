from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus

__all__ = [
    "Agenda",
    "AgendaEnd",
    "AgendaLink",
    "Evidence",
    "Group",
    "GroupResult",
    "Meeting",
    "NoteReconnection",
    "Proposal",
    "ProposalEnd",
    "ProposalLink",
    "ReconnectionResult",
    "Scope",
]


# 같은 제한 그룹의 입력·결과 값이므로 한 모듈에서 함께 관리합니다.
@dataclass(frozen=True, slots=True)
class Evidence:
    sequence: int
    text: str


@dataclass(frozen=True, slots=True)
class Proposal:
    proposal_id: str
    revision: int
    kind: ProposalKind
    content: str
    status: ProposalStatus
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True, slots=True)
class Agenda:
    agenda_id: str
    ordinal: int
    title: str
    proposal_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Meeting:
    note_id: str
    started_at: datetime
    original_request_id: str | None
    proposals: tuple[Proposal, ...]
    agendas: tuple[Agenda, ...]


@dataclass(frozen=True, slots=True)
class Scope:
    note_id: str
    proposal_ids: tuple[str, ...]
    agenda_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Group:
    group_id: str
    predecessors: tuple[Scope, ...]
    successors: tuple[Scope, ...]


@dataclass(frozen=True, slots=True)
class NoteReconnection:
    request_id: str
    project_id: str
    input_version: str
    groups: tuple[Group, ...]
    meetings: tuple[Meeting, ...]


@dataclass(frozen=True, slots=True)
class ProposalEnd:
    note_id: str
    proposal_id: str
    revision: int


@dataclass(frozen=True, slots=True)
class ProposalLink:
    source: ProposalEnd
    target: ProposalEnd
    kind: Literal["SUCCEEDS", "CONFLICTS_WITH", "SUPERSEDES", "CANCELS", "RESOLVES"]
    evidence_sequences: tuple[int, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class AgendaEnd:
    note_id: str
    agenda_id: str


@dataclass(frozen=True, slots=True)
class AgendaLink:
    source: AgendaEnd
    target: AgendaEnd


@dataclass(frozen=True, slots=True)
class GroupResult:
    group_id: str
    meeting_links: tuple[ProposalLink, ...]
    conflicts: tuple[ProposalLink, ...]
    agenda_links: tuple[AgendaLink, ...]


@dataclass(frozen=True, slots=True)
class ReconnectionResult:
    request_id: str
    input_version: str
    status: Literal["SUCCEEDED", "FAILED"]
    groups: tuple[GroupResult, ...]
    error_code: str | None
