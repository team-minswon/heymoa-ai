import socket
from contextlib import AsyncExitStack
from typing import Any, cast
from uuid import uuid4

import anyio
import httpx
import pytest
import redis.asyncio as valkey
from psycopg_pool import PoolTimeout
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as SqlTimeout

from heymoa.application.interfaces.locking import SingleFlight
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.container import assemble
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.persistence.checkpoints import (
    create_checkpoint_pool,
    create_checkpointer,
)
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies


@pytest.fixture
def database_environment(monkeypatch: pytest.MonkeyPatch, database_url: str) -> DatabaseSettings:
    values = {
        "DATABASE_URL": database_url,
        "DB_POOL_SIZE": "1",
        "DB_MAX_OVERFLOW": "1",
        "DB_POOL_TIMEOUT_SECONDS": "0.1",
        "DB_CHECKPOINT_POOL_MIN_SIZE": "0",
        "DB_CHECKPOINT_POOL_MAX_SIZE": "1",
        "DB_CHECKPOINT_POOL_TIMEOUT_SECONDS": "0.1",
        "DB_CHECKPOINT_KEEPALIVES_IDLE_SECONDS": "42",
        "DB_CHECKPOINT_KEEPALIVES_INTERVAL_SECONDS": "7",
        "DB_CHECKPOINT_KEEPALIVES_COUNT": "5",
        "DB_CHECKPOINT_TCP_USER_TIMEOUT_MS": "15000",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return DatabaseSettings()


async def test_환경변수의_풀_크기와_대기시간이_실제_PG_대여에_적용됩니다(
    database_environment: DatabaseSettings,
) -> None:
    settings = database_environment
    engine = create_engine(settings.url, settings)
    checkpoint = create_checkpoint_pool(settings.url, settings)
    try:
        await checkpoint.open()
        with anyio.fail_after(2):
            async with AsyncExitStack() as stack:
                first = await stack.enter_async_context(engine.connect())
                second = await stack.enter_async_context(engine.connect())
                third = await stack.enter_async_context(checkpoint.connection())
                row = await (await third.execute("SELECT pg_backend_pid() AS pid")).fetchone()
                pids = {
                    await first.scalar(text("SELECT pg_backend_pid()")),
                    await second.scalar(text("SELECT pg_backend_pid()")),
                    row["pid"],
                }
                assert len(pids) == 3
                with pytest.raises(SqlTimeout):
                    async with engine.connect():
                        pytest.fail("환경설정의 일반 풀 크기를 넘었습니다")
                with pytest.raises(PoolTimeout):
                    async with checkpoint.connection():
                        pytest.fail("환경설정의 checkpoint 풀 크기를 넘었습니다")
    finally:
        await checkpoint.close()
        await engine.dispose()


@pytest.mark.parametrize("enabled", [True, False])
async def test_checkpoint_환경설정이_실제_클라이언트_TCP_소켓에_적용됩니다(
    database_environment: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    monkeypatch.setenv("DB_CHECKPOINT_KEEPALIVES", str(enabled))
    settings = DatabaseSettings()
    pool = create_checkpoint_pool(settings.url, settings)
    try:
        await pool.open()
        async with pool.connection() as connection:
            await connection.execute("SELECT 1")
            with socket.fromfd(connection.fileno(), socket.AF_INET, socket.SOCK_STREAM) as stream:
                actual = [stream.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)]
                if enabled:
                    actual.extend(
                        stream.getsockopt(socket.IPPROTO_TCP, option)
                        for option in (
                            socket.TCP_KEEPIDLE,
                            socket.TCP_KEEPINTVL,
                            socket.TCP_KEEPCNT,
                            socket.TCP_USER_TIMEOUT,
                        )
                    )
                assert actual == ([1, 42, 7, 5, 15000] if enabled else [0])
    finally:
        await pool.close()


async def test_조립은_환경변수의_연결수를_회의와_프로젝트의_공유_실행에_적용합니다(
    database_environment: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "DB_POOL_SIZE": "3",
        "DB_MAX_OVERFLOW": "3",
        "LLM_API_KEY": "test",
        "GATEWAY_BASE_URL": "http://gateway.test",
        "SERVER_BASE_URL": "http://server.test",
        "INTERNAL_API_TOKEN": "test",
    }.items():
        monkeypatch.setenv(name, value)
    settings, policies = Settings.from_env(), load_policies()
    engine = create_engine(settings.database.url, settings.database)
    checkpoint = create_checkpoint_pool(settings.database.url, settings.database)
    stream = valkey.Redis()
    release, ready = anyio.Event(), anyio.Event()
    decisions: list[bool] = []

    async def occupy(running: SingleFlight) -> None:
        async with running.claim(str(uuid4())) as acquired:
            decisions.append(acquired)
            if len(decisions) == 2:
                ready.set()
            await release.wait()

    try:
        async with httpx.AsyncClient() as server:
            assembled = assemble(
                settings,
                policies,
                engine,
                server,
                create_checkpointer(checkpoint),
                StaticPrompts(policies.prompt_fallbacks),
                TiktokenCodec(),
                stream,
            )
            # 모델 실행 없이 두 서비스가 같은 잠금 자원을 공유하는지 확인합니다.
            meeting: SingleFlight = cast(Any, assembled.meeting_analysis)._running
            project: SingleFlight = cast(Any, assembled.project_analysis)._running
            with anyio.fail_after(5):
                async with anyio.create_task_group() as tasks:
                    tasks.start_soon(occupy, meeting)
                    tasks.start_soon(occupy, project)
                    await ready.wait()
                    try:
                        async with project.claim(str(uuid4())) as third:
                            assert (decisions, third) == ([True, True], False)
                    finally:
                        release.set()
    finally:
        await stream.aclose()
        await checkpoint.close()
        await engine.dispose()
