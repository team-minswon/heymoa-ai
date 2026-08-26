import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.locks import PgSingleFlight
from tests.integration.locks.support import (
    ANALYSIS_ID,
    backend_pid,
    fail_driver_close,
    fail_invalidate,
    fail_unlock,
    pause_after_statement,
    terminate_backend,
)


async def test_정상_본문은_connection_폐기_실패를_드러낸다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid = await backend_pid(engine)
    fail_unlock(monkeypatch, False)
    fail_invalidate(monkeypatch, RuntimeError("invalidate 실패"))
    await fail_driver_close(engine, monkeypatch, RuntimeError("driver close 실패"))

    with pytest.raises(RuntimeError, match="연결을 폐기하지 못했습니다"):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    await terminate_backend(peer_engine, pid)


async def test_취득_취소는_connection_폐기_실패보다_우선한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid = await backend_pid(engine)
    reached = pause_after_statement(monkeypatch, "pg_try_advisory_lock")
    fail_invalidate(monkeypatch, RuntimeError("invalidate 실패"))
    await fail_driver_close(engine, monkeypatch, RuntimeError("driver close 실패"))

    async def acquire() -> None:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("취득 결과가 미확정이면 본문에 들어가면 안 됩니다")

    task = asyncio.create_task(acquire())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    await terminate_backend(peer_engine, pid)


async def test_unlock_취소는_connection_폐기_실패보다_우선한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid = await backend_pid(engine)
    reached = pause_after_statement(monkeypatch, "pg_advisory_unlock")
    fail_invalidate(monkeypatch, RuntimeError("invalidate 실패"))
    await fail_driver_close(engine, monkeypatch, RuntimeError("driver close 실패"))

    async def release() -> None:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    task = asyncio.create_task(release())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    await terminate_backend(peer_engine, pid)
