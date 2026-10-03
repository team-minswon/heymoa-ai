from dataclasses import dataclass
from datetime import datetime

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["CommittedSegmentDto", "SegmentPageDto"]


@dataclass(frozen=True, slots=True)
class CommittedSegmentDto:
    segment_id: Tsid
    sequence: int
    text: str
    finalized_at: datetime


@dataclass(frozen=True, slots=True)
class SegmentPageDto:
    """아직 분류하지 않은 확정 전사 한 쪽입니다."""

    note_id: Tsid
    meeting_ended: bool
    boundary_sequence: int | None
    segments: tuple[CommittedSegmentDto, ...]
