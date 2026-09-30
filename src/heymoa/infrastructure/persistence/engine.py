"""데이터베이스 연결.

여기 사는 것은 파생 데이터뿐입니다: pgvector 임베딩, 분석 보관분, LangGraph checkpoint.
원본(note·user·workspace)은 server 소유라 API로만 들어옵니다. 이 DB가 통째로 사라져도
전부 다시 만들 수 있어야 합니다.
"""

from datetime import datetime
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.infrastructure.config.settings import DatabaseSettings

__all__ = [
    "Base",
    "connect_options",
    "create_engine",
    "create_session_factory",
    "database_now",
    "psycopg_url",
]

_APPLICATION_NAME = "heymoa-ai"
"""`pg_stat_activity` 에 남는 이름입니다. lane 들이 풀 하나를 같이 써서 lane 은 구분하지 않습니다."""


class Base(DeclarativeBase):
    """자체 테이블의 공통 조상입니다. checkpoint 테이블은 checkpointer가 직접 만듭니다."""


def create_engine(
    url: str, settings: DatabaseSettings, budget: DatabasePolicy, *, echo: bool = False
) -> AsyncEngine:
    """커넥션을 즉시 열지 않습니다. 기동이 DB 상태에 안 묶입니다.

    풀의 최대 연결은 정책의 일반 풀 몫 합입니다. `minimum_idle` 까지만 쉬는 동안 붙들고, 넘는
    연결은 반납할 때 닫습니다. SQLAlchemy 에는 유휴 시간으로 닫는 설정이 없어서 붙든 연결은
    `max_lifetime_seconds` 를 넘긴 뒤 다음 대여 때 갈아끼웁니다.
    """
    idle = min(budget.minimum_idle, budget.engine_connections)
    return create_async_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        pool_size=idle,
        max_overflow=budget.engine_connections - idle,
        pool_timeout=settings.pool_timeout_seconds,
        pool_recycle=budget.max_lifetime_seconds,
        connect_args=connect_options(settings),
    )


def connect_options(settings: DatabaseSettings) -> dict[str, Any]:
    """두 풀이 같이 쓰는 libpq 연결 인자입니다. DB 에서 서비스 이름으로 보이고, 중간 장비가
    조용히 버린 유휴 연결을 keepalive 로 알아냅니다."""
    return {
        "application_name": _APPLICATION_NAME,
        "keepalives": int(settings.checkpoint_keepalives),
        "keepalives_idle": settings.checkpoint_keepalives_idle_seconds,
        "keepalives_interval": settings.checkpoint_keepalives_interval_seconds,
        "keepalives_count": settings.checkpoint_keepalives_count,
        "tcp_user_timeout": settings.checkpoint_tcp_user_timeout_ms,
    }


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def database_now(session: AsyncSession) -> datetime:
    """DB 시계의 지금입니다. 임대는 태스크마다 다른 앱 시계가 아니라 이것으로 적고 판정합니다."""
    return cast(datetime, await session.scalar(select(func.now())))


def psycopg_url(url: str) -> str:
    """SQLAlchemy 방언 접두를 뗍니다. checkpointer는 psycopg에 직접 붙습니다.

    같은 DB를 가리키는 설정을 둘로 늘리면 반드시 갈라져서, 값 하나에서 변환합니다.
    """
    return url.replace("postgresql+psycopg://", "postgresql://", 1)
