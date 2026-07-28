"""데이터베이스 연결.

`heymoa_ai` database만 봅니다. **cross-database 쿼리 금지**가 상위 스펙의 원칙입니다.
server 소유 데이터(note·user·workspace)는 API payload로만 들어옵니다.

여기 사는 건 파생 데이터뿐입니다: pgvector 임베딩, LangGraph checkpoint.
이 DB가 통째로 소실돼도 server 데이터로 전부 재구성할 수 있어야 합니다.
"""

from collections.abc import AsyncIterator

from pgvector.sqlalchemy import Vector
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from heymoa_ai.infrastructure.config import DatabaseSettings

__all__ = [
    "Base",
    "Vector",
    "create_engine",
    "create_session_factory",
    "psycopg_url",
    "session_scope",
]


def psycopg_url(url: str) -> str:
    """SQLAlchemy 방언을 뗍니다. LangGraph checkpointer는 psycopg에 직접 붙습니다.

    안 떼면 `missing "=" after "postgresql+psycopg://…"`로 죽습니다. 설정을 둘로 늘리지 않는
    이유는 같은 DB를 가리키는 값이 둘이면 반드시 갈라지기 때문입니다.
    """
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


class Base(DeclarativeBase):
    """자체 테이블의 공통 조상입니다. LangGraph checkpoint 테이블은 여기 속하지 않습니다.
    그쪽은 checkpointer가 자기 마이그레이션으로 만듭니다."""


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    """엔진은 커넥션을 즉시 열지 않습니다. 덕분에 앱 기동이 DB 상태에 묶이지 않습니다."""
    return create_async_engine(settings.url, echo=settings.echo, pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """요청 스코프 세션. FastAPI 의존성으로 씁니다."""
    async with factory() as session:
        yield session
