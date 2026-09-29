from datetime import datetime

from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.sql.dml import ReturningInsert

from heymoa.application.dto.live.dispatch import Attempt, LiveProgress
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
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


def open_attempt_statement(attempt: Attempt, started_at: datetime) -> ReturningInsert[tuple[str]]:
    """시도를 엽니다. 회의에 이미 열린 시도가 있으면(`ix_live_context_attempts_open`) 아무것도 안 넣습니다."""
    return (
        insert(LiveContextAttemptRecord)
        .values(
            run_key=str(attempt.run_key),
            note_id=str(attempt.note_id),
            from_sequence=attempt.from_sequence,
            to_sequence=attempt.to_sequence,
            status=attempt.status.value,
            delivery_count=attempt.delivery_count,
            failure=attempt.failure,
            record=attempt.record,
            started_at=started_at,
        )
        .on_conflict_do_nothing(
            index_elements=[LiveContextAttemptRecord.note_id],
            index_where=LiveContextAttemptRecord.status == AttemptStatus.STARTED.value,
        )
        .returning(LiveContextAttemptRecord.run_key)
    )


def to_progress(row: LiveContextProgressRecord) -> LiveProgress:
    return LiveProgress(
        note_id=parse_tsid(row.note_id),
        watermark_sequence=row.watermark_sequence,
        boundary_sequence=row.boundary_sequence,
        lane_status=LaneStatus(row.lane_status),
        lane_failure=row.lane_failure,
        relation_judged=frozenset(row.relation_judged or ()),
    )


def to_attempt(row: LiveContextAttemptRecord) -> Attempt:
    return Attempt(
        run_key=parse_tsid(row.run_key),
        note_id=parse_tsid(row.note_id),
        from_sequence=row.from_sequence,
        to_sequence=row.to_sequence,
        status=AttemptStatus(row.status),
        delivery_count=row.delivery_count,
        failure=row.failure,
        next_attempt_at=row.next_attempt_at,
        started_at=row.started_at,
    )
