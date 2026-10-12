"""회의 중 확정을 기다리는 회의를 찾고, 회의마다 확정을 한 태스크만 돌리게 합니다."""

from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.agendas import DueNoteDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import AgendaSettleQueue
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.live.records import LiveAttemptRecord, LiveProgressRecord

__all__ = ["AgendaSettleQueueDao"]

_SETTLE = AgendaSettleProgressRecord


@component
class AgendaSettleQueueDao(BaseDao, AgendaSettleQueue):
    @transactional(READ_ONLY)
    def find_due_notes(self, every_batches: int, limit: int) -> tuple[DueNoteDto, ...]:
        progress, attempt = LiveProgressRecord, LiveAttemptRecord
        processed = (
            select(attempt.note_id, func.count().label("batches"))
            .where(fixed(attempt.status, AttemptStatus.PROCESSED))
            .group_by(attempt.note_id)
            .subquery()
        )
        settled = func.coalesce(_SETTLE.settled_batches, 0)
        statement = (
            select(progress.note_id, processed.c.batches, progress.watermark_sequence)
            .join(processed, processed.c.note_id == progress.note_id)
            .outerjoin(_SETTLE, _SETTLE.note_id == progress.note_id)
            .where(
                fixed(progress.lane_status, LaneStatus.ACTIVE),
                progress.boundary_sequence.is_(None),
                processed.c.batches - settled >= every_batches,
                # 다른 태스크가 맡은 회의는 빼야 그 회의들이 한 tick 의 자리를 다 차지하지 않습니다
                or_(_SETTLE.lease_expires_at.is_(None), _SETTLE.lease_expires_at <= func.now()),
            )
            .order_by(progress.processed_at, progress.note_id)
            .limit(limit)
        )
        return tuple(
            DueNoteDto(note_id, batches, watermark)
            for note_id, batches, watermark in current_session().execute(statement)
        )

    @transactional()
    def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        session = current_session()
        session.execute(insert(_SETTLE).values(note_id=note_id).on_conflict_do_nothing())
        expires_at = _SETTLE.lease_expires_at
        taken = session.scalar(
            update(_SETTLE)
            .where(_SETTLE.note_id == note_id, or_(expires_at.is_(None), expires_at <= func.now()))
            .values(lease_owner=owner, lease_expires_at=func.now() + timedelta(seconds=seconds))
            .returning(_SETTLE.note_id)
        )
        return taken is not None

    @transactional()
    def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        current_session().execute(
            update(_SETTLE)
            .where(_SETTLE.note_id == note_id, _SETTLE.lease_owner == owner)
            .values(lease_owner=None, lease_expires_at=None)
        )

    @transactional()
    def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
        """진행은 앞으로만 갑니다. 담당이 만료된 뒤 늦게 끝난 일꾼이 남은 진행을 되돌리지 않습니다."""
        current_session().execute(
            update(_SETTLE)
            .where(_SETTLE.note_id == note_id)
            .values(settled_batches=func.greatest(_SETTLE.settled_batches, batches))
        )
