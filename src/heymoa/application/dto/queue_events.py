"""server 가 큐로 보내는 사건을 우리 말로 옮긴 값입니다."""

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
    """삭제된 프로젝트나 채팅입니다."""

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
