import asyncio
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.pool import QueuePool

from heymoa.infrastructure.persistence.locks import PgSingleFlight
from tests.integration.locks.support import ANALYSIS_ID


def checked_out(engine: AsyncEngine) -> int:
    return cast(QueuePool, engine.sync_engine.pool).checkedout()


def fail_raw_once(monkeypatch: pytest.MonkeyPatch, failure: BaseException) -> None:
    original = AsyncConnection.get_raw_connection
    tripped = False

    async def fail_once(connection: AsyncConnection):  # type: ignore[no-untyped-def]
        nonlocal tripped
        if not tripped:
            tripped = True
            raise failure
        return await original(connection)

    monkeypatch.setattr(AsyncConnection, "get_raw_connection", fail_once)


async def test_raw_connection_취득_예외는_checked_out_connection을_반환한다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = RuntimeError("raw connection 실패")
    baseline = checked_out(engine)
    fail_raw_once(monkeypatch, failure)

    with pytest.raises(RuntimeError) as caught:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("raw connection 취득 전에는 본문에 들어가면 안 됩니다")

    assert caught.value is failure
    assert checked_out(engine) == baseline
    async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_raw_connection_정리_close_실패는_invalidate로_반환한다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw_failure = RuntimeError("raw connection 실패")
    original_close = AsyncConnection.close
    close_tripped = False
    baseline = checked_out(engine)
    fail_raw_once(monkeypatch, raw_failure)

    async def fail_close_once(connection: AsyncConnection) -> None:
        nonlocal close_tripped
        if not close_tripped:
            close_tripped = True
            raise RuntimeError("close 실패")
        await original_close(connection)

    monkeypatch.setattr(AsyncConnection, "close", fail_close_once)

    with pytest.raises(RuntimeError) as caught:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("raw connection 취득 전에는 본문에 들어가면 안 됩니다")

    assert caught.value is raw_failure
    assert checked_out(engine) == baseline


async def test_raw_connection_정리_close_timeout은_invalidate_시간을_남긴다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw_failure = RuntimeError("raw connection 실패")
    never = asyncio.Event()
    baseline = checked_out(engine)
    fail_raw_once(monkeypatch, raw_failure)

    async def hang_close(connection: AsyncConnection) -> None:
        await never.wait()

    monkeypatch.setattr(AsyncConnection, "close", hang_close)
    started = asyncio.get_running_loop().time()

    with pytest.raises(RuntimeError) as caught:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("raw connection 취득 전에는 본문에 들어가면 안 됩니다")

    assert caught.value is raw_failure
    assert asyncio.get_running_loop().time() - started < 1.5
    assert checked_out(engine) == baseline


async def test_raw_connection_취득_취소는_정리후_원_cancellation을_전파한다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reached = asyncio.Event()
    never = asyncio.Event()
    baseline = checked_out(engine)

    async def pause_raw(connection: AsyncConnection):  # type: ignore[no-untyped-def]
        reached.set()
        await never.wait()

    monkeypatch.setattr(AsyncConnection, "get_raw_connection", pause_raw)

    async def acquire() -> None:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("raw connection 취득 전에는 본문에 들어가면 안 됩니다")

    task = asyncio.create_task(acquire())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert checked_out(engine) == baseline
