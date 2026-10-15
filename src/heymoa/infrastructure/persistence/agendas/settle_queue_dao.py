"""회의 중 연결(안건·관계)을 기다리는 회의를 찾고, 회의마다 연결을 한 태스크만 돌리게 합니다."""

from datetime import timedelta

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.agendas import DueNoteDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import LinkQueue
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.live.records import LiveAttemptRecord, LiveProgressRecord
from heymoa.infrastructure.persistence.search.embeddings import EmbeddingStatus
from heymoa.infrastructure.persistence.search.records.proposal import ProposalIndexRecord

__all__ = ["LinkQueueDao"]

_SETTLE = AgendaSettleProgressRecord


@component
class LinkQueueDao(BaseDao, LinkQueue):
    @transactional(READ_ONLY)
    def find_due_notes(
        self, agenda_every: int, relation_every: int, limit: int
    ) -> tuple[DueNoteDto, ...]:
        progress, attempt, proposal = LiveProgressRecord, LiveAttemptRecord, ProposalIndexRecord
        processed = (
            select(attempt.note_id, func.count().label("batches"))
            .where(fixed(attempt.status, AttemptStatus.PROCESSED))
            .group_by(attempt.note_id)
            .subquery()
        )
        settled = func.coalesce(_SETTLE.settled_batches, 0)
        related = func.coalesce(_SETTLE.relation_settled_batches, 0)
        unembedded = exists().where(
            proposal.note_id == progress.note_id,
            fixed(proposal.embedding_status, EmbeddingStatus.PENDING),
        )
        statement = (
            select(
                progress.note_id,
                processed.c.batches,
                progress.watermark_sequence,
                settled,
                related,
                progress.boundary_sequence.is_not(None),
            )
            .join(processed, processed.c.note_id == progress.note_id)
            .outerjoin(_SETTLE, _SETTLE.note_id == progress.note_id)
            .where(
                fixed(progress.lane_status, LaneStatus.ACTIVE),
                or_(
                    and_(
                        progress.boundary_sequence.is_(None),
                        or_(
                            processed.c.batches - settled >= agenda_every,
                            processed.c.batches - related >= relation_every,
                        ),
                    ),
                    and_(
                        progress.watermark_sequence >= progress.boundary_sequence,
                        progress.indexed_at >= progress.processed_at,
                        _SETTLE.closed_at.is_(None),
                    ),
                ),
                ~unembedded,
                # 다른 태스크가 맡은 회의는 빼야 그 회의들이 한 tick 의 자리를 다 차지하지 않습니다
                or_(_SETTLE.lease_expires_at.is_(None), _SETTLE.lease_expires_at <= func.now()),
            )
            .order_by(progress.processed_at, progress.note_id)
            .limit(limit)
        )
        return tuple(DueNoteDto(*row) for row in current_session().execute(statement))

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
    def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        taken = current_session().scalar(
            update(_SETTLE)
            .where(_SETTLE.note_id == note_id, _SETTLE.lease_owner == owner)
            .values(lease_expires_at=func.now() + timedelta(seconds=seconds))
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

    @transactional()
    def mark_relation_batches(self, note_id: Tsid, batches: int) -> None:
        """진행은 앞으로만 갑니다(`mark_settled_batches` 와 같은 까닭)."""
        current_session().execute(
            update(_SETTLE)
            .where(_SETTLE.note_id == note_id)
            .values(
                relation_settled_batches=func.greatest(_SETTLE.relation_settled_batches, batches)
            )
        )

    @transactional()
    def mark_closed(self, note_id: Tsid) -> None:
        session = current_session()
        session.execute(insert(_SETTLE).values(note_id=note_id).on_conflict_do_nothing())
        session.execute(
            update(_SETTLE).where(_SETTLE.note_id == note_id).values(closed_at=func.now())
        )
