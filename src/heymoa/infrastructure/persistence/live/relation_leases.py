"""회의마다 관계 흐름을 한 태스크만 돌리는 임대입니다. 판정 동안 연결을 쥐지 않으려고 행 임대를 씁니다."""

from datetime import timedelta

from sqlalchemy import func, or_, update

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationLeases
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import Purpose, current_session
from heymoa.infrastructure.persistence.live.rows import LiveProgressRecord
from heymoa.infrastructure.persistence.live.statements import ensure_progress_statement

__all__ = ["PgRelationLeases"]


@component
class PgRelationLeases(PgRepository, RelationLeases, purpose=Purpose.RELATIONS):
    @transactional()
    def take_relation_lease(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        progress = LiveProgressRecord
        expires_at = progress.relation_lease_expires_at
        session = current_session()
        session.execute(ensure_progress_statement(note_id))
        taken = session.scalar(
            update(progress)
            .where(progress.note_id == note_id, or_(expires_at.is_(None), expires_at <= func.now()))
            .values(
                relation_lease_owner=owner,
                relation_lease_expires_at=func.now() + timedelta(seconds=seconds),
            )
            .returning(progress.note_id)
        )
        return taken is not None

    @transactional()
    def release_relation_lease(self, note_id: Tsid, owner: Tsid) -> None:
        progress = LiveProgressRecord
        current_session().execute(
            update(progress)
            .where(progress.note_id == note_id, progress.relation_lease_owner == owner)
            .values(relation_lease_owner=None, relation_lease_expires_at=None)
        )
