from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.engine import psycopg_url

__all__ = ["create_checkpoint_pool", "create_checkpointer"]


def create_checkpoint_pool(
    url: str, settings: DatabaseSettings, budget: DatabasePolicy
) -> AsyncConnectionPool[Any]:
    """checkpoint 몫만큼 여는 풀입니다. `minimum_idle` 을 넘는 연결은 psycopg 기본 유휴 시간
    (10분) 뒤 닫습니다."""
    return AsyncConnectionPool(
        psycopg_url(url),
        open=False,
        min_size=min(budget.minimum_idle, budget.checkpoint_share),
        max_size=budget.checkpoint_share,
        max_lifetime=budget.max_lifetime_seconds,
        timeout=settings.checkpoint_pool_timeout_seconds,
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "keepalives": int(settings.checkpoint_keepalives),
            "keepalives_idle": settings.checkpoint_keepalives_idle_seconds,
            "keepalives_interval": settings.checkpoint_keepalives_interval_seconds,
            "keepalives_count": settings.checkpoint_keepalives_count,
            "tcp_user_timeout": settings.checkpoint_tcp_user_timeout_ms,
        },
    )


def create_checkpointer(pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    return AsyncPostgresSaver(pool)
