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

__all__ = ["Base", "create_engine", "create_session_factory", "psycopg_url"]


class Base(DeclarativeBase):
    """자체 테이블의 공통 조상입니다. checkpoint 테이블은 checkpointer가 직접 만듭니다."""


def create_engine(url: str, *, echo: bool = False) -> AsyncEngine:
    """커넥션을 즉시 열지 않습니다. 기동이 DB 상태에 안 묶입니다."""
    return create_async_engine(url, echo=echo, pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


def psycopg_url(url: str) -> str:
    """SQLAlchemy 방언 접두를 뗍니다. checkpointer는 psycopg에 직접 붙습니다.

    같은 DB를 가리키는 설정을 둘로 늘리면 반드시 갈라져서, 값 하나에서 변환합니다.
    """
    return url.replace("postgresql+psycopg://", "postgresql://", 1)
