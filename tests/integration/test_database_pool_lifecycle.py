from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any
from uuid import uuid4

import anyio
import psycopg
import pytest
from psycopg import sql
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import Column, Integer, MetaData, Table, insert, text
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.persistence.checkpoints import create_checkpoint_pool
from heymoa.infrastructure.persistence.engine import (
    create_engine,
    create_session_factory,
    psycopg_url,
)
from tests.factories.policies import POOL


@pytest.fixture
async def pools(database_url: str) -> AsyncIterator[tuple[AsyncEngine, AsyncConnectionPool[Any]]]:
    policy = DatabaseSettings.model_validate(
        {**POOL.model_dump(), "pool_size": 2, "max_overflow": 0}
    )
    engine = create_engine(database_url, policy)
    checkpoint = create_checkpoint_pool(database_url, policy)
    await checkpoint.open()
    try:
        yield engine, checkpoint
    finally:
        await checkpoint.close()
        await engine.dispose()


@asynccontextmanager
async def borrowed(
    engine: AsyncEngine,
    checkpoint: AsyncConnectionPool[Any],
) -> AsyncIterator[set[int]]:
    async with AsyncExitStack() as stack:
        connections = [await stack.enter_async_context(engine.connect()) for _ in range(2)]
        pids = {
            int(await connection.scalar(text("SELECT pg_backend_pid()")))
            for connection in connections
        }
        for _ in range(checkpoint.max_size):
            connection = await stack.enter_async_context(checkpoint.connection())
            row = await (await connection.execute("SELECT pg_backend_pid() AS pid")).fetchone()
            pids.add(row["pid"])
        yield pids


async def test_반환한_연결을_재사용하고_종료하면_PG_세션도_해제됩니다(
    database_url: str,
    pools: tuple[AsyncEngine, AsyncConnectionPool[Any]],
) -> None:
    engine, checkpoint = pools
    with anyio.fail_after(5):
        async with borrowed(engine, checkpoint) as first:
            pass
        async with borrowed(engine, checkpoint) as repeated:
            assert repeated == first
    await checkpoint.close()
    await engine.dispose()
    async with await psycopg.AsyncConnection.connect(
        psycopg_url(database_url), autocommit=True
    ) as observer:
        with anyio.fail_after(2):
            while True:
                row = await (
                    await observer.execute(
                        "SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(%s)",
                        (list(first),),
                    )
                ).fetchone()
                if row == (0,):
                    break
                await anyio.sleep(0.01)
        assert row == (0,)


async def test_취소한_실행의_두_풀_연결을_다음_실행이_다시_사용합니다(
    pools: tuple[AsyncEngine, AsyncConnectionPool[Any]],
) -> None:
    engine, checkpoint = pools
    entered = anyio.Event()

    async def cancelled() -> None:
        async with borrowed(engine, checkpoint):
            entered.set()
            await anyio.sleep_forever()

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(cancelled)
        await entered.wait()
        tasks.cancel_scope.cancel()
    with anyio.fail_after(2):
        async with borrowed(engine, checkpoint) as pids:
            assert len(pids) == 2 + checkpoint.max_size


async def test_checkpoint_자동커밋과_일반_트랜잭션_롤백을_함께_유지합니다(
    pools: tuple[AsyncEngine, AsyncConnectionPool[Any]],
) -> None:
    engine, checkpoint = pools
    table = Table("budget_probe_" + uuid4().hex, MetaData(), Column("value", Integer))
    name = sql.Identifier(table.name)
    sessions = create_session_factory(engine)
    async with checkpoint.connection() as connection:
        await connection.execute(sql.SQL("CREATE TABLE {} (value integer)").format(name))
        try:
            with anyio.fail_after(2):
                with pytest.raises(RuntimeError, match="rollback"):
                    async with sessions() as session, session.begin():
                        await session.execute(insert(table).values(value=1))
                        raise RuntimeError("rollback")
                row = await (
                    await connection.execute(
                        sql.SQL("SELECT count(*) AS count FROM {}").format(name)
                    )
                ).fetchone()
                assert row == {"count": 0}
        finally:
            await connection.execute(sql.SQL("DROP TABLE {}").format(name))
