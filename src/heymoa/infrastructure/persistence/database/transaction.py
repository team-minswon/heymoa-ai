"""트랜잭션 하나의 방식과 경계 안에서 세션을 꺼내는 함수를 담습니다."""

import enum
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

__all__ = [
    "READ_ONLY",
    "READ_WRITE",
    "SERIALIZABLE",
    "Isolation",
    "TransactionOptions",
    "current_session",
    "database_now",
]

SESSION: ContextVar[Session] = ContextVar("session")
"""경계가 연 세션입니다. 경계 안의 스레드에서만 값이 있습니다."""


class Isolation(enum.StrEnum):
    READ_COMMITTED = "READ COMMITTED"
    SERIALIZABLE = "SERIALIZABLE"


@dataclass(frozen=True)
class TransactionOptions:
    """트랜잭션 하나의 방식입니다."""

    read_only: bool = False
    isolation: Isolation = Isolation.READ_COMMITTED
    serialization_retries: int = 0
    """`40001` 직렬화 실패를 처음부터 다시 하는 횟수입니다. `SERIALIZABLE` 에서만 의미가 있습니다."""


READ_ONLY = TransactionOptions(read_only=True)
READ_WRITE = TransactionOptions()
SERIALIZABLE = TransactionOptions(isolation=Isolation.SERIALIZABLE, serialization_retries=3)


def current_session() -> Session:
    """경계가 연 세션을 꺼냅니다.

    Raises:
        LookupError: 경계 밖에서 불렀을 때입니다.
    """
    return SESSION.get()


def database_now() -> datetime:
    """DB 시계의 지금 시각을 읽습니다."""
    return cast(datetime, current_session().scalar(select(func.now())))
