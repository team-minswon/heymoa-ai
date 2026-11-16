"""server 가 큐로 보내는 사건의 우리 말입니다. wire(camelCase) 해석은 `infrastructure/workers/queue_events.py` 가 합니다."""

from dataclasses import dataclass
from datetime import datetime

from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "MeetingAnalysisRequestedDto",
    "MeetingReviewApprovedDto",
    "NoteReconnectionRequestedDto",
    "ScopeDeletedDto",
]


@dataclass(frozen=True, slots=True)
class ScopeDeletedDto:
    """지운 프로젝트나 채팅입니다."""

    target_id: Tsid
    deleted_at: datetime


@dataclass(frozen=True, slots=True)
class MeetingReviewApprovedDto:
    project_id: Tsid
    workspace_id: Tsid
    note_id: Tsid
    approval_version: int
    approved_by: Tsid
    approved_at: datetime


@dataclass(frozen=True, slots=True)
class NoteReconnectionRequestedDto:
    request_id: str
    project_id: str


@dataclass(frozen=True, slots=True)
class MeetingAnalysisRequestedDto:
    request_id: Tsid
    requested_at: datetime
