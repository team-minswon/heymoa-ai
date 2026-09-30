import dataclasses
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
        "DB_POOL_TIMEOUT_SECONDS": "0.1",
        "DB_CHECKPOINT_POOL_TIMEOUT_SECONDS": "0.1",
        "DB_CHECKPOINT_KEEPALIVES_IDLE_SECONDS": "42",
        "DB_CHECKPOINT_KEEPALIVES_INTERVAL_SECONDS": "7",
        "DB_CHECKPOINT_KEEPALIVES_COUNT": "5",
        "DB_CHECKPOINT_TCP_USER_TIMEOUT_MS": "15000",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return DatabaseSettings()


SMALL = load_policies().database.model_copy(
    update={
        "live_share": 1,
        "analysis_share": 2,
        "chat_share": 1,
        "background_share": 1,
        "checkpoint_share": 1,
        "minimum_idle": 1,
    }
)
"""일반 풀 다섯·checkpoint 하나짜리 예산입니다. 몫마다 정책이 받는 가장 작은 값입니다."""


async def test_정책의_연결_몫과_환경변수의_대기시간이_실제_PG_대여에_적용됩니다(
    database_environment: DatabaseSettings,
) -> None:
    settings = database_environment
    engine = create_engine(settings.url, settings, SMALL)
    checkpoint = create_checkpoint_pool(settings.url, settings, SMALL)
    try:
        await checkpoint.open()
        with anyio.fail_after(2):
            async with AsyncExitStack() as stack:
                connections = [
                    await stack.enter_async_context(engine.connect())
                    for _ in range(SMALL.engine_connections)
                ]
                last = await stack.enter_async_context(checkpoint.connection())
                row = await (await last.execute("SELECT pg_backend_pid() AS pid")).fetchone()
                pids = {
                    *[
                        await connection.scalar(text("SELECT pg_backend_pid()"))
                        for connection in connections
                    ],
                    row["pid"],
                }
                assert len(pids) == SMALL.engine_connections + 1
                with pytest.raises(SqlTimeout):
                    async with engine.connect():
                        pytest.fail("정책의 일반 풀 몫을 넘었습니다")
                with pytest.raises(PoolTimeout):
                    async with checkpoint.connection():
                        pytest.fail("정책의 checkpoint 몫을 넘었습니다")
    finally:
        await checkpoint.close()
        await engine.dispose()


def _keepalive_options() -> list[tuple[int, int]]:
    """이 플랫폼이 이름을 가진 킵얼라이브 옵션과 기대값. libpq 가 플랫폼 차이를 흡수하므로
    검사도 같은 이름으로 본다 — 유휴 시간은 리눅스가 `TCP_KEEPIDLE`, macOS 가
    `TCP_KEEPALIVE` 이고 `TCP_USER_TIMEOUT` 은 리눅스에만 있다 (APP-684).

    **없는 것만 건너뛴다.** 리눅스에서는 넷을 그대로 보므로 CI 가 약해지지 않는다.
    """
    named = (
        (("TCP_KEEPIDLE", "TCP_KEEPALIVE"), 42),
        (("TCP_KEEPINTVL",), 7),
        (("TCP_KEEPCNT",), 5),
        (("TCP_USER_TIMEOUT",), 15000),
    )
    options = []
    for names, value in named:
        option = next((getattr(socket, name) for name in names if hasattr(socket, name)), None)
        if option is not None:
            options.append((option, value))
    return options


@pytest.mark.parametrize("enabled", [True, False])
async def test_checkpoint_환경설정이_실제_클라이언트_TCP_소켓에_적용됩니다(
    database_environment: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    monkeypatch.setenv("DB_CHECKPOINT_KEEPALIVES", str(enabled))
    settings = DatabaseSettings()
    pool = create_checkpoint_pool(settings.url, settings, SMALL)
    try:
        await pool.open()
        async with pool.connection() as connection:
            await connection.execute("SELECT 1")
            with socket.fromfd(connection.fileno(), socket.AF_INET, socket.SOCK_STREAM) as stream:
                # **켜졌나만 본다.** 리눅스는 1 을, macOS 는 플래그 비트(8)를 돌려준다
                keepalive = stream.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
                assert bool(keepalive) is enabled

                if enabled:
                    options = _keepalive_options()
                    actual = [
                        stream.getsockopt(socket.IPPROTO_TCP, option) for option, _ in options
                    ]
                    assert actual == [value for _, value in options]
    finally:
        await pool.close()


async def test_DB에서_두_풀의_연결이_서비스_이름으로_보입니다(
    database_environment: DatabaseSettings,
) -> None:
    settings = database_environment
    engine = create_engine(settings.url, settings, SMALL)
    checkpoint = create_checkpoint_pool(settings.url, settings, SMALL)
    try:
        await checkpoint.open()
        async with engine.connect() as connection, checkpoint.connection() as other:
            row = await (await other.execute("SHOW application_name")).fetchone()
            names = (
                await connection.scalar(text("SHOW application_name")),
                row["application_name"],
            )
        assert names == ("heymoa-ai", "heymoa-ai")
    finally:
        await checkpoint.close()
        await engine.dispose()


async def test_조립은_정책의_분석_몫을_회의와_프로젝트의_공유_실행에_적용합니다(
    database_environment: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "LLM_API_KEY": "test",
        "GATEWAY_BASE_URL": "http://gateway.test",
        "SERVER_BASE_URL": "http://server.test",
        "INTERNAL_API_TOKEN": "test",
    }.items():
        monkeypatch.setenv(name, value)
    settings = Settings.from_env()
    two_analyses = SMALL.model_copy(update={"analysis_share": 4})
    policies = dataclasses.replace(load_policies(), database=two_analyses)
    engine = create_engine(settings.database.url, settings.database, two_analyses)
    checkpoint = create_checkpoint_pool(settings.database.url, settings.database, two_analyses)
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
                embeddings=cast(Any, None),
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
