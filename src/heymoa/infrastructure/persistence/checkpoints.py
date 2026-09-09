from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.engine import psycopg_url

__all__ = ["create_checkpoint_pool", "create_checkpointer"]


def create_checkpoint_pool(url: str, settings: DatabaseSettings) -> AsyncConnectionPool[Any]:
    return AsyncConnectionPool(
        psycopg_url(url),
        open=False,
        min_size=settings.checkpoint_pool_min_size,
        max_size=settings.checkpoint_pool_max_size,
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
