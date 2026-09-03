from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.sql.dml import ReturningInsert

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)


def boundary_upsert_statement(
    note_id: Tsid, boundary_sequence: int
) -> ReturningInsert[tuple[LiveContextProgressRecord]]:
    return (
        insert(LiveContextProgressRecord)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=boundary_sequence,
            lane_status=LaneStatus.ACTIVE.value,
            lane_failure=None,
        )
        .on_conflict_do_update(
            index_elements=[LiveContextProgressRecord.note_id],
            set_={"boundary_sequence": boundary_sequence},
            where=(
                (
                    LiveContextProgressRecord.boundary_sequence.is_(None)
                    | (LiveContextProgressRecord.boundary_sequence == boundary_sequence)
                )
                & (LiveContextProgressRecord.watermark_sequence <= boundary_sequence)
            ),
        )
        .returning(LiveContextProgressRecord)
    )


def lane_upsert_statement(
    note_id: Tsid, status: LaneStatus, failure: str
) -> ReturningInsert[tuple[LiveContextProgressRecord]]:
    return (
        insert(LiveContextProgressRecord)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=status.value,
            lane_failure=failure,
        )
        .on_conflict_do_update(
            index_elements=[LiveContextProgressRecord.note_id],
            set_={"lane_status": status.value, "lane_failure": failure},
        )
        .returning(LiveContextProgressRecord)
    )


def ensure_progress_statement(note_id: Tsid) -> Insert:
    return (
        insert(LiveContextProgressRecord)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=LaneStatus.ACTIVE.value,
            lane_failure=None,
        )
        .on_conflict_do_nothing(index_elements=[LiveContextProgressRecord.note_id])
    )


def attempt_row_query(attempt: PreparedAttempt) -> LiveContextAttemptRecord:
    return LiveContextAttemptRecord(**attempt_values(attempt))


def retry_upsert_statement(attempt: PreparedAttempt) -> ReturningInsert[tuple[str]]:
    statement = insert(LiveContextAttemptRecord).values(**attempt_values(attempt))
    excluded = statement.excluded
    has_same_identity = (
        (LiveContextAttemptRecord.note_id == excluded.note_id)
        & (LiveContextAttemptRecord.from_sequence == excluded.from_sequence)
        & (LiveContextAttemptRecord.to_sequence == excluded.to_sequence)
        & (LiveContextAttemptRecord.status == AttemptStatus.RETRYABLE_FAILURE.value)
    )
    valid_count = (excluded.retry_count == LiveContextAttemptRecord.retry_count + 1) | (
        (excluded.retry_count == LiveContextAttemptRecord.retry_count)
        & LiveContextAttemptRecord.failure.is_not_distinct_from(excluded.failure)
    )
    return statement.on_conflict_do_update(
        index_elements=[LiveContextAttemptRecord.run_key],
        set_={"retry_count": excluded.retry_count, "failure": excluded.failure},
        where=has_same_identity & valid_count,
    ).returning(LiveContextAttemptRecord.run_key)


def attempt_values(attempt: PreparedAttempt) -> dict[str, object]:
    return {
        "run_key": str(attempt.run_key),
        "note_id": str(attempt.note_id),
        "from_sequence": attempt.from_sequence,
        "to_sequence": attempt.to_sequence,
        "snapshot_key": attempt.snapshot_key,
        "status": attempt.status.value,
        "retry_count": attempt.retry_count,
        "republish_count": attempt.republish_count,
        "payload": attempt.payload,
        "payload_hash": attempt.payload_hash,
        "failure": attempt.failure,
    }
