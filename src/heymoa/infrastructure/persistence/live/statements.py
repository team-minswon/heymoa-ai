"""진행 행 · 시도 행을 세우는 upsert 문장입니다. 여러 저장소가 같은 문장으로 진행 행을 먼저 세웁니다."""

from datetime import datetime

from sqlalchemy import Update, func, update
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.sql.dml import ReturningInsert

from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.live.records import LiveAttemptRecord, LiveProgressRecord

__all__ = [
    "boundary_upsert_statement",
    "ensure_progress_statement",
    "lane_upsert_statement",
    "open_attempt_statement",
    "relation_mark_statement",
]


def boundary_upsert_statement(
    note_id: Tsid, boundary_sequence: int
) -> ReturningInsert[tuple[LiveProgressRecord]]:
    return (
        insert(LiveProgressRecord)
        .values(
            note_id=note_id,
            watermark_sequence=0,
            boundary_sequence=boundary_sequence,
            lane_status=LaneStatus.ACTIVE,
            lane_failure=None,
        )
        .on_conflict_do_update(
            index_elements=[LiveProgressRecord.note_id],
            set_={"boundary_sequence": boundary_sequence},
            where=(
                (
                    LiveProgressRecord.boundary_sequence.is_(None)
                    | (LiveProgressRecord.boundary_sequence == boundary_sequence)
                )
                & (LiveProgressRecord.watermark_sequence <= boundary_sequence)
            ),
        )
        .returning(LiveProgressRecord)
    )


def lane_upsert_statement(
    note_id: Tsid, status: LaneStatus, failure: str
) -> ReturningInsert[tuple[LiveProgressRecord]]:
    return (
        insert(LiveProgressRecord)
        .values(
            note_id=note_id,
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=status,
            lane_failure=failure,
        )
        .on_conflict_do_update(
            index_elements=[LiveProgressRecord.note_id],
            set_={"lane_status": status.value, "lane_failure": failure},
        )
        .returning(LiveProgressRecord)
    )


def ensure_progress_statement(note_id: Tsid) -> Insert:
    return (
        insert(LiveProgressRecord)
        .values(
            note_id=note_id,
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=LaneStatus.ACTIVE,
            lane_failure=None,
        )
        .on_conflict_do_nothing(index_elements=[LiveProgressRecord.note_id])
    )


def open_attempt_statement(
    attempt: AttemptDto, started_at: datetime
) -> ReturningInsert[tuple[Tsid]]:
    """시도를 엽니다. 회의에 이미 열린 시도가 있으면(`ix_live_context_attempts_open`) 아무것도 안 넣습니다."""
    return (
        insert(LiveAttemptRecord)
        .values(
            run_key=attempt.run_key,
            note_id=attempt.note_id,
            from_sequence=attempt.from_sequence,
            to_sequence=attempt.to_sequence,
            status=attempt.status,
            delivery_count=attempt.delivery_count,
            failure=attempt.failure,
            record=attempt.record,
            started_at=started_at,
        )
        .on_conflict_do_nothing(
            index_elements=[LiveAttemptRecord.note_id],
            index_where=fixed(LiveAttemptRecord.status, AttemptStatus.STARTED),
        )
        .returning(LiveAttemptRecord.run_key)
    )


def relation_mark_statement(note_id: Tsid) -> Update:
    """회의를 관계 판정 대기로 표시합니다. 색인에 열린 명제를 넣는 트랜잭션 안에서 부릅니다."""
    progress = LiveProgressRecord
    return (
        update(progress)
        .where(progress.note_id == note_id)
        .values(relation_mark=progress.relation_mark + 1, relation_marked_at=func.now())
    )
