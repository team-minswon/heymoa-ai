"""원장 row 와 attempt DTO 사이의 변환과, 규칙을 row 에 적용하는 얇은 다리입니다.

규칙 자체는 `domain.value_objects.live_dispatch` 에 있습니다.
"""

from heymoa.application.dto.live.dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_dispatch import (
    AttemptStatus,
    LaneStatus,
    next_retry_count,
    next_watermark,
    same_terminal_result,
)
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)

__all__ = [
    "advance_watermark",
    "committed_retry_count",
    "has_same_identity",
    "is_terminal_replay",
    "to_attempt",
    "to_progress",
]


def has_same_identity(row: LiveContextAttemptRecord, attempt: PreparedAttempt) -> bool:
    return (
        row.run_key == str(attempt.run_key)
        and row.note_id == str(attempt.note_id)
        and row.from_sequence == attempt.from_sequence
        and row.to_sequence == attempt.to_sequence
    )


def committed_retry_count(
    row: LiveContextAttemptRecord, attempt: PreparedAttempt, status: AttemptStatus
) -> int:
    return next_retry_count(AttemptStatus(row.status), row.retry_count, attempt.retry_count, status)


def is_terminal_replay(
    row: LiveContextAttemptRecord,
    status: AttemptStatus,
    failure: str | None,
    watermark_sequence: int | None,
) -> bool:
    return same_terminal_result(
        AttemptStatus(row.status), row.failure, row.to_sequence, status, failure, watermark_sequence
    )


def advance_watermark(
    row: LiveContextProgressRecord, attempt_to_sequence: int, watermark_sequence: int | None
) -> None:
    row.watermark_sequence = next_watermark(
        row.watermark_sequence, row.boundary_sequence, attempt_to_sequence, watermark_sequence
    )


def to_progress(row: LiveContextProgressRecord) -> LiveProgress:
    return LiveProgress(
        note_id=parse_tsid(row.note_id),
        watermark_sequence=row.watermark_sequence,
        boundary_sequence=row.boundary_sequence,
        lane_status=LaneStatus(row.lane_status),
        lane_failure=row.lane_failure,
    )


def to_attempt(row: LiveContextAttemptRecord) -> PreparedAttempt:
    return PreparedAttempt(
        run_key=parse_tsid(row.run_key),
        note_id=parse_tsid(row.note_id),
        from_sequence=row.from_sequence,
        to_sequence=row.to_sequence,
        snapshot_key=row.snapshot_key,
        payload=row.payload,
        payload_hash=row.payload_hash,
        status=AttemptStatus(row.status),
        retry_count=row.retry_count,
        republish_count=row.republish_count,
        failure=row.failure,
    )
