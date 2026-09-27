import asyncio
import contextlib
import logging

import anyio
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.infrastructure.persistence.locks import PgSingleFlight
from tests.integration.locks.support import (
    ANALYSIS_ID,
    backend_pid,
    fail_driver_close,
    fail_invalidate,
    fail_unlock,
    hang_before_statement,
    pause_after_statement,
    raise_after_statement,
    terminate_backend,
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
    await asyncio.wait_for(release(), timeout=2.0)
    assert asyncio.get_running_loop().time() - started < 1.5

    assert await backend_pid(engine) != before
    async with PgSingleFlight(peer_engine).claim(ANALYSIS_ID) as claimed:
        assert claimed


async def test_unlock_timeout은_폐기가_되면_본문_결과를_덮지_않는다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """본문은 자기 세션에서 이미 커밋됐고 잠금은 PG 가 연결 종료로 풉니다.

    여기서 TimeoutError 를 올리면 성공한 tick 이 격리 ERROR 로 찍힙니다.
    """
    pause_after_statement(monkeypatch, "pg_advisory_unlock")

    async def release() -> str:
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed
        return "본문 결과"

    assert await asyncio.wait_for(release(), timeout=2.0) == "본문 결과"


async def test_unlock_timeout은_WARNING으로_남긴다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    pause_after_statement(monkeypatch, "pg_advisory_unlock")

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.persistence.locks"):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    assert [record.levelno for record in caplog.records] == [logging.WARNING]


async def test_unlock_timeout_중_본문_실패는_그대로_올라간다(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pause_after_statement(monkeypatch, "pg_advisory_unlock")

    with pytest.raises(ValueError, match="본문 실패"):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID):
            raise ValueError("본문 실패")


async def test_unlock_timeout_뒤_폐기도_실패하면_드러낸다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """잠금을 쥔 연결이 살아 있을 수 있는 판입니다. 이것까지 삼키면 note 가 소리 없이 굶습니다."""
    pid = await backend_pid(engine)
    pause_after_statement(monkeypatch, "pg_advisory_unlock")
    fail_invalidate(monkeypatch, RuntimeError("invalidate 실패"))
    await fail_driver_close(engine, monkeypatch, RuntimeError("driver close 실패"))

    with pytest.raises(RuntimeError, match="연결을 폐기하지 못했습니다"):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

    await terminate_backend(peer_engine, pid)


async def test_unlock_timeout_뒤_invalidate가_닫기_실패를_삼켜도_잠금을_남기지_않는다(
    engine: AsyncEngine,
    peer_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """invalidate 는 드라이버 close 실패를 로그만 남기고 삼킵니다. 그것을 폐기로 믿으면
    잠금을 쥔 세션이 살아 있는데 해제를 성공으로 돌려줍니다."""
    hang_before_statement(monkeypatch, "pg_advisory_unlock")
    await fail_driver_close(engine, monkeypatch, RuntimeError("driver close 실패"))

    with contextlib.suppress(RuntimeError):
        async with PgSingleFlight(engine).claim(ANALYSIS_ID) as claimed:
            assert claimed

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
