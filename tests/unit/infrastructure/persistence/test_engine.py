"""일반 DB 풀의 연결 설정입니다. URL 방언은 SQLAlchemy와 psycopg가 나눠 씁니다."""

from typing import Any

from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.engine import create_engine, psycopg_url
from heymoa.infrastructure.policies.loading import load_policies

URL = "postgresql+psycopg://u:p@localhost:1/db"
BUDGET = load_policies().database


def test_checkpointer가_읽을_수_있게_방언을_뗀다() -> None:
    """psycopg는 SQLAlchemy 방언을 못 읽습니다 — `missing "=" after …`로 죽습니다."""
    assert psycopg_url("postgresql+psycopg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_방언이_없으면_그대로_둔다() -> None:
    assert psycopg_url("postgresql://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_오래된_연결을_수명_정책대로_갈아끼웁니다() -> None:
    """오래 산 백엔드는 캐시가 불어 DB 메모리를 먹습니다."""
    engine = create_engine(URL, DatabaseSettings(), BUDGET)

    assert engine.pool._recycle == BUDGET.max_lifetime_seconds  # noqa: SLF001 — SQLAlchemy가 공개면을 안 줍니다


def test_풀의_최대_연결은_일반_풀_몫의_합입니다() -> None:
    engine = create_engine(URL, DatabaseSettings(), BUDGET)
    pool: Any = engine.pool

    assert pool.size() + pool._max_overflow == BUDGET.engine_connections  # noqa: SLF001


def test_쉬는_동안_붙들어_두는_연결은_최소_유휴_수입니다() -> None:
    """넘는 연결은 반납할 때 닫힙니다."""
    engine = create_engine(URL, DatabaseSettings(), BUDGET)
    pool: Any = engine.pool

    assert pool.size() == BUDGET.minimum_idle
