from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.infrastructure.persistence.engine import psycopg_url

__all__ = ["create_checkpoint_pool", "create_checkpointer"]


def create_checkpoint_pool(url: str, policy: DatabasePolicy) -> AsyncConnectionPool[Any]:
    return AsyncConnectionPool(
        psycopg_url(url),
        open=False,
        min_size=0,
        max_size=policy.checkpoint_pool_size,
        timeout=policy.checkout_timeout_seconds,
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
            "tcp_user_timeout": 10_000,
        },
    )


def create_checkpointer(pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    return AsyncPostgresSaver(pool)
