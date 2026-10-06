"""관계 흐름이 판정할 새 명제와, 판정을 마친 명제입니다."""

from collections.abc import Sequence

from sqlalchemy import all_, and_, bindparam, exists, func, select, update

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationQueueRepository, UnjudgedNoteDto
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.domain.value_objects.proposal import ProposalStatus
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.live.records import LiveProgressRecord
from heymoa.infrastructure.persistence.search.records.proposal import ProposalIndexRecord

__all__ = ["RelationQueueDao"]


@component
class RelationQueueDao(BaseDao, RelationQueueRepository):
    @transactional(READ_ONLY)
    def find_judged_by_note_id(self, note_id: Tsid) -> frozenset[str]:
        judged = current_session().scalar(
            select(LiveProgressRecord.relation_judged).where(LiveProgressRecord.note_id == note_id)
        )
        return frozenset(judged or ())

    @transactional(READ_ONLY)
    def find_unjudged_notes(self, limit: int) -> tuple[UnjudgedNoteDto, ...]:
        progress, index = LiveProgressRecord, ProposalIndexRecord
        # 조건은 부분 색인 `ix_live_context_progress_relation_pending` 과 같아야 그 색인을 탑니다.
        pending = (
            select(progress)
            .where(
                fixed(progress.lane_status, LaneStatus.ACTIVE),
                progress.relation_mark > progress.relation_drained_mark,
                progress.watermark_sequence > 0,
            )
            .order_by(progress.relation_marked_at, progress.note_id)
            .limit(limit)
            .subquery()
        )
        ids = func.array_agg(index.candidate_id).filter(index.candidate_id.is_not(None))
        statement = (
            select(
                pending.c.note_id,
                pending.c.watermark_sequence,
                pending.c.relation_mark,
                pending.c.boundary_sequence,
                ids,
            )
            .outerjoin(
                index,
                and_(
                    index.note_id == pending.c.note_id,
                    index.status == ProposalStatus.OPEN.value,
                    index.candidate_id != all_(pending.c.relation_judged),
                ),
            )
            .group_by(*(pending.c[name] for name in _GROUPED))
            .order_by(pending.c.relation_marked_at, pending.c.note_id)
        )
        return tuple(
            UnjudgedNoteDto(note_id, watermark, frozenset(found or ()), mark, boundary is not None)
            for note_id, watermark, mark, boundary, found in current_session().execute(statement)
        )

    @transactional()
    def defer_mark(self, note_id: Tsid) -> None:
        progress = LiveProgressRecord
        current_session().execute(
            update(progress)
            .where(progress.note_id == note_id)
            .values(relation_marked_at=func.now())
        )

    @transactional()
    def mark_drained(self, note_id: Tsid, mark: int) -> None:
        progress, index = LiveProgressRecord, ProposalIndexRecord
        unjudged = exists().where(
            index.note_id == progress.note_id,
            index.status == ProposalStatus.OPEN.value,
            index.candidate_id != all_(progress.relation_judged),
        )
        current_session().execute(
            update(progress)
            .where(progress.note_id == note_id, progress.relation_mark == mark, ~unjudged)
            .values(relation_drained_mark=mark)
        )

    @transactional()
    def save_judged(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        column = LiveProgressRecord.relation_judged
        current_session().execute(
            update(LiveProgressRecord)
            .where(LiveProgressRecord.note_id == note_id)
            .values(
                relation_judged=func.array_cat(
                    column, bindparam("judged", list(propositions), type_=column.type)
                )
            )
        )


_GROUPED = (
    "note_id",
    "watermark_sequence",
    "relation_mark",
    "boundary_sequence",
    "relation_marked_at",
)
