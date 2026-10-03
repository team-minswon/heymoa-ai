"""트랜잭션 하나의 방식과, 경계 안에서 세션을 꺼내는 자리입니다. 경계는 `gateway.py`, 리포지토리 바탕은 `repository.py` 입니다.

방식(읽기 전용 · 격리 · 직렬화 실패 재시도 · 목적)은 `TxSettings` 값 하나로 받습니다. 세션은 인자로
넘기지 않고 `current_session()` 으로 꺼냅니다. 경계 메서드는 동기라 안에서 LLM · 서버 호출을 할 수 없고,
그래서 트랜잭션이 바깥 호출을 기다리는 동안 연결을 쥐는 일이 생기지 않습니다.
"""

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
    "Purpose",
    "TxSettings",
    "current_session",
    "database_now",
]

SESSION: ContextVar[Session] = ContextVar("session")
"""경계가 연 세션입니다. 경계 안의 스레드에서만 값이 있습니다."""


class Purpose(enum.StrEnum):
    """DB 연결을 쓰는 목적입니다. 설정이 아니라 관측 태그입니다 — DB 에서 `heymoa-ai:<값>` 으로 보이고
    지표가 이 단위로 갈립니다."""

    LIVE = "live"
    RELATIONS = "relations"
    CHAT = "chat"
    CHECKPOINT = "checkpoint"
    ANALYSIS = "analysis"
    MAINTENANCE = "maintenance"


class Isolation(enum.StrEnum):
    READ_COMMITTED = "READ COMMITTED"
    SERIALIZABLE = "SERIALIZABLE"


@dataclass(frozen=True)
class TxSettings:
    """트랜잭션 하나의 방식입니다. 상한과 목적별 몫은 정책이 채웁니다."""

    read_only: bool = False
    isolation: Isolation = Isolation.READ_COMMITTED
    serialization_retries: int = 0
    """`40001` 직렬화 실패를 처음부터 다시 하는 횟수입니다. `SERIALIZABLE` 에서만 의미가 있습니다."""
    purpose: Purpose | None = None
    """비우면 리포지토리 클래스의 목적을 씁니다."""


READ_ONLY = TxSettings(read_only=True)
READ_WRITE = TxSettings()
SERIALIZABLE = TxSettings(isolation=Isolation.SERIALIZABLE, serialization_retries=3)


def current_session() -> Session:
    """경계 안에서만 부릅니다. 밖에서 부르면 `LookupError` 입니다."""
    return SESSION.get()


def database_now() -> datetime:
    """DB 시계의 지금입니다. 임대는 태스크마다 다른 앱 시계가 아니라 이것으로 적고 판정합니다."""
    return cast(datetime, current_session().scalar(select(func.now())))
