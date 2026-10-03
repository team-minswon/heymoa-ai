"""색인 작업이 따라잡을 회의와, 따라잡은 시각입니다."""

from datetime import datetime

from sqlalchemy import or_, select, update

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.indexing import LiveIndexProgress, UnindexedNote
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
)
from heymoa.infrastructure.persistence.live.rows import LiveProgressRecord

__all__ = ["PgLiveIndexProgress"]


@component
class PgLiveIndexProgress(PgRepository, LiveIndexProgress, purpose=Purpose.LIVE):
    @transactional(READ_ONLY)
    def find_unindexed_notes(self, limit: int) -> tuple[UnindexedNote, ...]:
        progress = LiveProgressRecord
        statement = (
            select(progress.note_id, progress.boundary_sequence, progress.processed_at)
            .where(
                fixed(progress.lane_status, LaneStatus.ACTIVE),
                progress.processed_at.is_not(None),
                or_(progress.indexed_at.is_(None), progress.processed_at > progress.indexed_at),
                progress.boundary_sequence.is_not(None),
                progress.watermark_sequence == progress.boundary_sequence,
            )
            .order_by(progress.processed_at)
            .limit(limit)
        )
        return tuple(
            UnindexedNote(note_id, boundary, processed_at)
            for note_id, boundary, processed_at in current_session().execute(statement)
        )

    @transactional()
    def mark_indexed(self, note_id: Tsid, processed_at: datetime) -> None:
        progress = LiveProgressRecord
        current_session().execute(
            update(progress)
            .where(
                progress.note_id == note_id,
                or_(progress.indexed_at.is_(None), progress.indexed_at < processed_at),
            )
            .values(indexed_at=processed_at)
        )
