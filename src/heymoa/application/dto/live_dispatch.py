from dataclasses import dataclass
from datetime import datetime

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

__all__ = [
    "ApplyResult",
    "CommittedSegment",
    "MeetingDiscovery",
    "PreparedApply",
    "PreparedAttempt",
    "SegmentPage",
    "LiveProgress",
]


@dataclass(frozen=True, slots=True)
class MeetingDiscovery:
    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None


@dataclass(frozen=True, slots=True)
class CommittedSegment:
    segment_id: Tsid
    sequence: int
    text: str
    finalized_at: datetime


@dataclass(frozen=True, slots=True)
class SegmentPage:
    note_id: Tsid
    meeting_ended: bool
    boundary_sequence: int | None
    segments: tuple[CommittedSegment, ...]


@dataclass(frozen=True, slots=True)
class LiveProgress:
    note_id: Tsid
    watermark_sequence: int
    boundary_sequence: int | None
    lane_status: LaneStatus = LaneStatus.ACTIVE
    lane_failure: str | None = None


@dataclass(frozen=True, slots=True)
class PreparedApply:
    payload: bytes
    payload_hash: str


@dataclass(frozen=True, slots=True)
class PreparedAttempt:
    run_key: Tsid
    note_id: Tsid
    from_sequence: int
    to_sequence: int
    snapshot_key: str | None
    payload: bytes | None
    payload_hash: str | None
    status: AttemptStatus
    retry_count: int
    failure: str | None


@dataclass(frozen=True, slots=True)
class ApplyResult:
    status: ApplyStatus
    failure: str | None = None
