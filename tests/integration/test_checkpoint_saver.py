"""checkpoint 풀의 쿼리 상한 — 매달린 쿼리 하나가 풀 연결을 쥔 채 다른 채팅을 세우지 않는가.

저장기는 라이브러리 `AsyncPostgresSaver` 그대로입니다. 상한은 풀 연결 인자(`options`)가 겁니다.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

import psycopg
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from heymoa.infrastructure.persistence.checkpoints import (
    create_checkpoint_pool,
    create_checkpointer,
    setup_checkpoints,
)
from heymoa.infrastructure.persistence.engine import psycopg_url
from tests.factories.policies import BUDGET, POOL

STUCK = "0CHATSTUCK001"


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}


@pytest.fixture
async def pool(checkpoint_db: str) -> AsyncGenerator[AsyncConnectionPool[Any]]:
    made = create_checkpoint_pool(checkpoint_db, POOL, BUDGET)
    await made.open(wait=True)
    yield made
    await made.close()


@pytest.fixture
async def short_saver(checkpoint_db: str) -> AsyncGenerator[AsyncPostgresSaver]:
    """쿼리 상한을 짧게 둔 저장기입니다. 매달린 쿼리가 테스트 시간 안에 끊깁니다."""
    await setup_checkpoints(checkpoint_db)
    budget = BUDGET.model_copy(update={"checkpoint_statement_timeout_seconds": 0.2})
    made = create_checkpoint_pool(checkpoint_db, POOL, budget)
    await made.open(wait=True)
    yield create_checkpointer(made)
    await made.close()


@asynccontextmanager
async def _row_locked(url: str, thread_id: str) -> AsyncIterator[None]:
    """다른 세션이 그 채팅의 checkpoint 행을 잡고 놓지 않는 판입니다. 같은 행에 쓰는 쿼리가 매달립니다."""
    blocker = await psycopg.AsyncConnection.connect(psycopg_url(url))
    try:
        await blocker.execute(
            "SELECT 1 FROM checkpoints WHERE thread_id = %s FOR UPDATE", (thread_id,)
        )
        yield
    finally:
        await blocker.rollback()
        await blocker.close()


async def test_매달린_쓰기는_statement_timeout_에서_끊긴다(
    checkpoint_db: str, short_saver: AsyncPostgresSaver
) -> None:
    checkpoint = empty_checkpoint()
    await short_saver.aput(_config(STUCK), checkpoint, {}, {})

    async with _row_locked(checkpoint_db, STUCK):
        with pytest.raises(psycopg.errors.QueryCanceled):
            async with asyncio.timeout(2):
                await short_saver.aput(_config(STUCK), checkpoint, {}, {})


async def test_끊긴_뒤_같은_풀로_다음_쓰기가_된다(
    checkpoint_db: str, short_saver: AsyncPostgresSaver
) -> None:
    checkpoint = empty_checkpoint()
    await short_saver.aput(_config(STUCK), checkpoint, {}, {})
    async with _row_locked(checkpoint_db, STUCK):
        with suppress(psycopg.errors.QueryCanceled):
            await short_saver.aput(_config(STUCK), checkpoint, {}, {})

    await short_saver.aput(_config(STUCK), checkpoint, {}, {})

    assert await short_saver.aget_tuple(_config(STUCK)) is not None


async def test_setup_을_두_번_불러도_된다(checkpoint_db: str) -> None:
    await setup_checkpoints(checkpoint_db)
    await setup_checkpoints(checkpoint_db)


async def test_풀_연결에는_쿼리_상한이_걸려_있다(
    checkpoint_db: str, pool: AsyncConnectionPool[Any]
) -> None:
    await setup_checkpoints(checkpoint_db)
    async with pool.connection() as conn:
        row = await (await conn.execute("SHOW statement_timeout")).fetchone()

    assert row == {"statement_timeout": "10s"}
