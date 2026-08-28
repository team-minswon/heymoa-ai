from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.sql.dml import ReturningInsert

from heymoa.application.dto.live_dispatch import PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.live_context.rows import (
    LiveContextAttemptRow,
    LiveContextProgressRow,
)


def boundary_upsert(
    note_id: Tsid, boundary_sequence: int
) -> ReturningInsert[tuple[LiveContextProgressRow]]:
    return (
        insert(LiveContextProgressRow)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=boundary_sequence,
            lane_status=LaneStatus.ACTIVE.value,
            lane_failure=None,
        )
        .on_conflict_do_update(
            index_elements=[LiveContextProgressRow.note_id],
            set_={"boundary_sequence": boundary_sequence},
            where=(
                (
                    LiveContextProgressRow.boundary_sequence.is_(None)
                    | (LiveContextProgressRow.boundary_sequence == boundary_sequence)
                )
                & (LiveContextProgressRow.watermark_sequence <= boundary_sequence)
            ),
        )
        .returning(LiveContextProgressRow)
    )


def lane_upsert(
    note_id: Tsid, status: LaneStatus, failure: str
) -> ReturningInsert[tuple[LiveContextProgressRow]]:
    return (
        insert(LiveContextProgressRow)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=status.value,
            lane_failure=failure,
        )
        .on_conflict_do_update(
            index_elements=[LiveContextProgressRow.note_id],
            set_={"lane_status": status.value, "lane_failure": failure},
        )
        .returning(LiveContextProgressRow)
    )


def ensure_progress(note_id: Tsid) -> Insert:
    return (
        insert(LiveContextProgressRow)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=LaneStatus.ACTIVE.value,
            lane_failure=None,
        )
        .on_conflict_do_nothing(index_elements=[LiveContextProgressRow.note_id])
    )


def attempt_row(attempt: PreparedAttempt) -> LiveContextAttemptRow:
    return LiveContextAttemptRow(**attempt_values(attempt))


def retry_upsert(attempt: PreparedAttempt) -> ReturningInsert[tuple[str]]:
    statement = insert(LiveContextAttemptRow).values(**attempt_values(attempt))
    excluded = statement.excluded
    same_identity = (
        (LiveContextAttemptRow.note_id == excluded.note_id)
        & (LiveContextAttemptRow.from_sequence == excluded.from_sequence)
        & (LiveContextAttemptRow.to_sequence == excluded.to_sequence)
        & (LiveContextAttemptRow.status == AttemptStatus.RETRYABLE_FAILURE.value)
    )
    valid_count = (excluded.retry_count == LiveContextAttemptRow.retry_count + 1) | (
        (excluded.retry_count == LiveContextAttemptRow.retry_count)
        & LiveContextAttemptRow.failure.is_not_distinct_from(excluded.failure)
    )
    return statement.on_conflict_do_update(
        index_elements=[LiveContextAttemptRow.run_key],
        set_={"retry_count": excluded.retry_count, "failure": excluded.failure},
        where=same_identity & valid_count,
    ).returning(LiveContextAttemptRow.run_key)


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
