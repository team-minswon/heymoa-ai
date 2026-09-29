import asyncio
import logging

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from heymoa.infrastructure.persistence.locks import PgTurnLock
from tests.integration.locks.support import (
    CHAT_ID,
    backend_pid,
    fail_unlock,
    pause_after_statement,
)


async def test_취득_ack_취소는_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await backend_pid(engine)
    reached = pause_after_statement(monkeypatch, "pg_advisory_lock")

    async def acquire() -> None:
        async with PgTurnLock(engine).hold(CHAT_ID):
            pytest.fail("취득 결과가 미확정이면 본문에 들어가면 안 됩니다")

    task = asyncio.create_task(acquire())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await backend_pid(engine) != before
    async with asyncio.timeout(1):
        async with PgTurnLock(peer_engine).hold(CHAT_ID):
            pass


async def test_unlock_false는_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await backend_pid(engine)
    fail_unlock(monkeypatch, False)

    with pytest.raises(RuntimeError):
        async with PgTurnLock(engine).hold(CHAT_ID):
            pass

    assert await backend_pid(engine) != before
    async with asyncio.timeout(1):
        async with PgTurnLock(peer_engine).hold(CHAT_ID):
            pass


async def test_unlock_뒤_close_timeout은_폐기가_되면_성공으로_남기고_WARNING_만_낸다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """잠금은 풀렸고 연결은 폐기로 닫혔습니다. 여기서 TimeoutError 를 올리면 끝난 턴이 실패로 찍힙니다."""
    original = AsyncConnection.close
    hung = False

    async def close(connection: AsyncConnection) -> None:
        nonlocal hung
        if not hung:
            hung = True
            await asyncio.Event().wait()
        await original(connection)

    monkeypatch.setattr(AsyncConnection, "close", close)

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.persistence.locks"):
        async with PgTurnLock(engine).hold(CHAT_ID):
            pass

    assert [record.levelno for record in caplog.records] == [logging.WARNING]
