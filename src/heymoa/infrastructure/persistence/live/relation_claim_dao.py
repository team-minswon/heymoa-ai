"""회의마다 관계 흐름을 한 태스크만 돌리는 담당입니다. 판정 동안 연결을 쥐지 않으려고 행 담당을 씁니다."""

from datetime import timedelta

from sqlalchemy import func, or_, update

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationClaimRepository
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import current_session
from heymoa.infrastructure.persistence.live.records import LiveProgressRecord
from heymoa.infrastructure.persistence.live.statements import ensure_progress_statement

__all__ = ["RelationClaimDao"]


@component
class RelationClaimDao(BaseDao, RelationClaimRepository):
    @transactional()
    def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        progress = LiveProgressRecord
        expires_at = progress.relation_claimed_until
        session = current_session()
        session.execute(ensure_progress_statement(note_id))
        taken = session.scalar(
            update(progress)
            .where(progress.note_id == note_id, or_(expires_at.is_(None), expires_at <= func.now()))
            .values(
                relation_claimed_by=owner,
                relation_claimed_until=func.now() + timedelta(seconds=seconds),
            )
            .returning(progress.note_id)
        )
        return taken is not None

    @transactional()
    def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        progress = LiveProgressRecord
        current_session().execute(
            update(progress)
            .where(progress.note_id == note_id, progress.relation_claimed_by == owner)
            .values(relation_claimed_by=None, relation_claimed_until=None)
        )
