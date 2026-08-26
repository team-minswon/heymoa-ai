import asyncio

import anyio
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.locks import PgSingleFlight
from tests.integration.locks.support import (
    ANALYSIS_ID,
    backend_pid,
    fail_invalidate,
    fail_unlock,
    pause_after_statement,
    raise_after_statement,
)


async def test_취득_ack_취소는_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await backend_pid(engine)
    reached = pause_after_statement(monkeypatch, "pg_try_advisory_lock")

    async def acquire() -> None:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("취득 결과가 미확정이면 본문에 들어가면 안 됩니다")

    task = asyncio.create_task(acquire())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_취득_ack_timeout은_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await backend_pid(engine)
    pause_after_statement(monkeypatch, "pg_try_advisory_lock")

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            async with PgSingleFlight(engine).claim(ANALYSIS_ID):
                pytest.fail("취득 결과가 미확정이면 본문에 들어가면 안 됩니다")

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_취득_ack_예외는_원인을_보존하고_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = RuntimeError("취득 ack 실패")
    before = await backend_pid(engine)
    raise_after_statement(monkeypatch, "pg_try_advisory_lock", failure)

    with pytest.raises(RuntimeError) as caught:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            pytest.fail("취득 결과가 미확정이면 본문에 들어가면 안 됩니다")

    assert caught.value is failure
    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_본문_취소에서도_unlock을_마친다(
    engine: AsyncEngine, peer_engine: AsyncEngine
) -> None:
    entered = asyncio.Event()
    scopes: list[anyio.CancelScope] = []

    async def run() -> None:
        with anyio.CancelScope() as scope:
            scopes.append(scope)
            async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
                assert claimed
                entered.set()
                await anyio.sleep_forever()
        assert scope.cancelled_caught

    task = asyncio.create_task(run())
    await entered.wait()
    scopes[0].cancel()
    await task

    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_unlock_ack_취소는_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await backend_pid(engine)
    reached = pause_after_statement(monkeypatch, "pg_advisory_unlock")

    async def release() -> None:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    task = asyncio.create_task(release())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_unlock_cleanup은_총_시간이_유한하다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await backend_pid(engine)
    pause_after_statement(monkeypatch, "pg_advisory_unlock")

    async def release() -> None:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    started = asyncio.get_running_loop().time()
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(release(), timeout=2.0)
    assert asyncio.get_running_loop().time() - started < 1.5

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


@pytest.mark.parametrize("failure", [False, RuntimeError("unlock 실패")])
async def test_unlock_실패는_연결을_폐기한다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    failure: object,
) -> None:
    before = await backend_pid(engine)
    fail_unlock(monkeypatch, failure)

    with pytest.raises(RuntimeError):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


@pytest.mark.parametrize("failure", [RuntimeError("invalidate 실패"), None])
async def test_invalidate_실패는_physical_connection을_닫는다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException | None,
) -> None:
    before = await backend_pid(engine)
    fail_unlock(monkeypatch, False)
    fail_invalidate(monkeypatch, failure)

    with pytest.raises(RuntimeError):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed
