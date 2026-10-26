"""새 실행 등록과 체크포인트 쓰기를 같은 DB 행으로 직렬화합니다."""

from typing import Annotated

from sqlalchemy import Text, delete, event, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from heymoa.application.dto.turn_lease import CURRENT_TURN_LEASE, TurnLease
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import Base
from heymoa.infrastructure.persistence.database.transaction import current_session
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

__all__ = [
    "PgTurnFence",
    "close_chat_fence",
    "require_checkpoint_owner",
    "delete_checkpoint_owner",
]

_DELETED = "deleted"
"""삭제된 채팅의 펜스 토큰입니다. 실행 토큰(uuid4 hex)과 겹치지 않아 어느 실행도 소유자가 못 됩니다."""


class _TurnFenceRecord(Base):
    __tablename__ = "chat_turn_fences"

    chat_id: Mapped[str] = mapped_column(Text, primary_key=True)
    token: Mapped[str] = mapped_column(Text)


@component
class PgTurnFence(BaseDao):
    def __init__(self, database: Annotated[TransactionRunner, Inject]) -> None:
        super().__init__(database)

    @transactional()
    def claim(self, lease: TurnLease) -> None:
        lease.require_live()
        statement = insert(_TurnFenceRecord).values(chat_id=lease.chat_id, token=lease.token)
        claimed = current_session().scalar(
            statement.on_conflict_do_update(
                index_elements=["chat_id"],
                set_={"token": statement.excluded.token},
                where=_TurnFenceRecord.token != _DELETED,
            ).returning(_TurnFenceRecord.chat_id)
        )
        if claimed is None:
            raise DomainError("삭제된 채팅이라 실행하지 않습니다")
        _guard_commit(current_session(), lease)


def require_checkpoint_owner(thread_id: str) -> None:
    lease = CURRENT_TURN_LEASE.get()
    if lease is None:
        return  # 채팅 실행 밖의 공식 저장기 적합성·관리 호출은 임대가 없습니다.
    _require_checkpoint_lease(lease)
    if thread_id != lease.chat_id:
        raise DomainError("실행 임대와 체크포인트 채팅이 다릅니다")
    session = current_session()
    owner = session.scalar(
        select(_TurnFenceRecord.token)
        .where(_TurnFenceRecord.chat_id == thread_id)
        .with_for_update()
    )
    if owner != lease.token:
        raise DomainError("새 채팅 실행이 체크포인트를 넘겨받았습니다")
    _guard_commit(session, lease)


def _guard_commit(session: Session, lease: TurnLease) -> None:
    # 외부 쓰기 영수증에는 걸지 않습니다. 이 체크포인트 트랜잭션의 커밋만 검사합니다.
    event.listen(session, "before_commit", lambda _: _require_checkpoint_lease(lease), once=True)


def _require_checkpoint_lease(lease: TurnLease) -> None:
    lease.require_live()
    if lease.closed:
        raise DomainError("채팅 실행이 끝나 체크포인트 쓰기를 중단했습니다")


def delete_checkpoint_owner(thread_id: str) -> None:
    current_session().execute(delete(_TurnFenceRecord).where(_TurnFenceRecord.chat_id == thread_id))


def close_chat_fence(chat_id: str) -> None:
    """펜스를 삭제 표식으로 바꿉니다. 돌던 실행은 다음 체크포인트 쓰기에서, 새 실행은 `claim` 에서 멈춥니다."""
    statement = insert(_TurnFenceRecord).values(chat_id=chat_id, token=_DELETED)
    current_session().execute(
        statement.on_conflict_do_update(index_elements=["chat_id"], set_={"token": _DELETED})
    )
