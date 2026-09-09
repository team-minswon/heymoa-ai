"""데이터베이스 연결.

여기 사는 것은 파생 데이터뿐입니다: pgvector 임베딩, 분석 보관분, LangGraph checkpoint.
원본(note·user·workspace)은 server 소유라 API로만 들어옵니다. 이 DB가 통째로 사라져도
전부 다시 만들 수 있어야 합니다.
"""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from heymoa.infrastructure.config.settings import DatabaseSettings

__all__ = ["Base", "create_engine", "create_session_factory", "psycopg_url"]


class Base(DeclarativeBase):
    """자체 테이블의 공통 조상입니다. checkpoint 테이블은 checkpointer가 직접 만듭니다."""


def create_engine(url: str, pool: DatabaseSettings, *, echo: bool = False) -> AsyncEngine:
    """커넥션을 즉시 열지 않습니다. 기동이 DB 상태에 안 묶입니다.

    풀 크기를 환경설정에서 받습니다. 실시간 lane 의 동시 실행 상한이 이 값에서 나오는데,
    라이브러리 기본값에 기대면 그쪽이 바뀔 때 상한이 조용히 무의미해집니다.
    """
    return create_async_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        pool_size=pool.pool_size,
        max_overflow=pool.max_overflow,
        pool_timeout=pool.pool_timeout_seconds,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


def psycopg_url(url: str) -> str:
    """SQLAlchemy 방언 접두를 뗍니다. checkpointer는 psycopg에 직접 붙습니다.

    같은 DB를 가리키는 설정을 둘로 늘리면 반드시 갈라져서, 값 하나에서 변환합니다.
    """
    return url.replace("postgresql+psycopg://", "postgresql://", 1)
