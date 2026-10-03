"""관계 흐름이 판정할 새 명제와, 판정을 마친 명제입니다."""

from collections.abc import Sequence

from sqlalchemy import all_, bindparam, func, select, update

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationArrivals, UnjudgedNote
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.domain.value_objects.proposal import ProposalStatus
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
)
from heymoa.infrastructure.persistence.live.rows import LiveProgressRecord
from heymoa.infrastructure.persistence.live.statements import ensure_progress_statement
from heymoa.infrastructure.persistence.search.rows.proposal import ProposalIndexRecord

__all__ = ["PgRelationArrivals"]


@component
class PgRelationArrivals(PgRepository, RelationArrivals, purpose=Purpose.RELATIONS):
    @transactional(READ_ONLY)
    def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]:
        judged = current_session().scalar(
            select(LiveProgressRecord.relation_judged).where(LiveProgressRecord.note_id == note_id)
        )
        return frozenset(judged or ())

    @transactional(READ_ONLY)
    def find_unjudged_notes(self, limit: int) -> tuple[UnjudgedNote, ...]:
        progress, index = LiveProgressRecord, ProposalIndexRecord
        statement = (
            select(
                progress.note_id, progress.watermark_sequence, func.array_agg(index.candidate_id)
            )
            .join(index, index.note_id == progress.note_id)
            .where(
                fixed(progress.lane_status, LaneStatus.ACTIVE),
                progress.watermark_sequence > 0,
                progress.boundary_sequence.is_(None),
                index.status == ProposalStatus.OPEN.value,
                index.candidate_id != all_(progress.relation_judged),
            )
            .group_by(progress.note_id, progress.watermark_sequence)
            .order_by(progress.note_id)
            .limit(limit)
        )
        return tuple(
            UnjudgedNote(note_id, watermark, frozenset(ids))
            for note_id, watermark, ids in current_session().execute(statement)
        )

    @transactional()
    def record_judged_propositions(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        column = LiveProgressRecord.relation_judged
        session = current_session()
        session.execute(ensure_progress_statement(note_id))
        session.execute(
            update(LiveProgressRecord)
            .where(LiveProgressRecord.note_id == note_id)
            .values(
                relation_judged=func.array_cat(
                    column, bindparam("judged", list(propositions), type_=column.type)
                )
            )
        )
