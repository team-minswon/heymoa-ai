"""advisory lock으로 겹침을 막습니다. 인스턴스가 여럿이어도 동작합니다.

잠금을 쥔 동안 커넥션 하나가 묶입니다. 동시 실행이 늘면 풀 크기도 같이 봐야 합니다.
"""

import inspect
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import anyio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.pool import PoolProxiedConnection

from heymoa.application.interfaces.locking import SingleFlight, TurnLock

__all__ = ["PgSingleFlight", "PgTurnLock"]

logger = logging.getLogger(__name__)

ANALYSIS_SPACE = 1
TURN_SPACE = 2
"""용도가 다른 잠금이 같은 키로 부딪히지 않게 공간을 나눕니다."""

_CLEANUP_SECONDS = 1.0
_UNLOCK_SECONDS = 0.4
_INVALIDATE_SECONDS = 0.3


class _LockCleanupError(RuntimeError):
    pass


async def _bounded[T](
    deadline: float,
    action: Callable[[], Awaitable[T]],
) -> tuple[T | None, BaseException | None]:
    remaining = deadline - anyio.current_time()
    if remaining <= 0:
        return None, TimeoutError()
    try:
        with anyio.move_on_after(remaining) as timeout:
            result = await action()
    except BaseException as error:
        return None, error
    if timeout.cancelled_caught:
        return None, TimeoutError()
    return result, None


async def _close_driver(driver: Any) -> None:
    result = driver.close()
    if inspect.isawaitable(result):
        await result


def _is_driver_closed(driver: Any) -> bool:
    return getattr(driver, "closed", False) is True


async def _discard(
    connection: AsyncConnection,
    raw: PoolProxiedConnection,
    driver: Any,
    reason: BaseException,
    deadline: float,
) -> BaseException | None:
    stage = min(deadline, anyio.current_time() + _INVALIDATE_SECONDS)
    _, error = await _bounded(stage, lambda: connection.invalidate(reason))
    # invalidate 는 드라이버 close 실패를 삼킵니다. 표식만 보면 잠금을 쥔 세션이 살아남습니다.
    if error is None and connection.invalidated and _is_driver_closed(driver):
        return None
    detach_error: BaseException | None = None
    try:
        raw.detach()
    except BaseException as error:
        detach_error = error
    _, close_error = await _bounded(deadline, lambda: _close_driver(driver))
    if close_error is None and detach_error is None:
        return None
    return _LockCleanupError("advisory lock 연결을 폐기하지 못했습니다")


async def _close_unlocked(
    connection: AsyncConnection,
    raw: PoolProxiedConnection,
    driver: Any,
    deadline: float,
) -> BaseException | None:
    # 닫기가 늘어져도 폐기할 시간은 남깁니다.
    _, error = await _bounded(deadline - _INVALIDATE_SECONDS, connection.close)
    if error is None:
        return None
    return await _discard_after(connection, raw, driver, error, deadline, stage="close")


async def _discard_after(
    connection: AsyncConnection,
    raw: PoolProxiedConnection,
    driver: Any,
    failure: BaseException,
    deadline: float,
    *,
    stage: str,
    key: str | None = None,
) -> BaseException | None:
    """정리 단계가 실패한 연결을 폐기합니다. 응답이 늦었을 뿐이고 폐기가 되면 성공으로 봅니다.

    연결이 닫혔으니 잠금은 PG 가 풀었고, 본문은 자기 세션에서 이미 끝났습니다.
    """
    discard_error = await _discard(connection, raw, driver, failure, deadline)
    if isinstance(failure, anyio.get_cancelled_exc_class()):
        return failure
    if discard_error is None and isinstance(failure, TimeoutError):
        logger.warning(
            "advisory lock 연결 응답이 늦어 폐기했습니다: stage=%s",
            stage,
            extra={"lock_key": key} if key is not None else None,
        )
        return None
    return discard_error or failure


async def _release(
    connection: AsyncConnection,
    raw: PoolProxiedConnection,
    driver: Any,
    space: int,
    key: str,
    deadline: float,
) -> BaseException | None:
    unlock_deadline = min(deadline, anyio.current_time() + _UNLOCK_SECONDS)
    unlocked, error = await _bounded(
        unlock_deadline,
        lambda: connection.scalar(
            text("SELECT pg_advisory_unlock(:space, hashtext(:key))"),
            {"space": space, "key": key},
        ),
    )
    if error is None and unlocked is True:
        return await _close_unlocked(connection, raw, driver, deadline)
    failure = error or _LockCleanupError("advisory lock을 해제하지 못했습니다")
    return await _discard_after(
        connection, raw, driver, failure, deadline, stage=f"unlock:{space}", key=key
    )


async def _finish(
    connection: AsyncConnection,
    raw: PoolProxiedConnection,
    driver: Any,
    space: int,
    key: str,
    claimed: bool,
) -> BaseException | None:
    deadline = anyio.current_time() + _CLEANUP_SECONDS
    with anyio.CancelScope(shield=True):
        if claimed:
            result = await _release(connection, raw, driver, space, key, deadline)
        else:
            result = await _close_unlocked(connection, raw, driver, deadline)
    return result


async def _poison_after_acquire(
    connection: AsyncConnection,
    raw: PoolProxiedConnection,
    driver: Any,
    error: BaseException,
) -> None:
    deadline = anyio.current_time() + _CLEANUP_SECONDS
    with anyio.CancelScope(shield=True):
        await _discard(connection, raw, driver, error, deadline)


async def _close_before_raw(connection: AsyncConnection, reason: BaseException) -> None:
    deadline = anyio.current_time() + _CLEANUP_SECONDS
    close_deadline = deadline - _INVALIDATE_SECONDS
    with anyio.CancelScope(shield=True):
        _, close_error = await _bounded(close_deadline, connection.close)
        if close_error is not None or not connection.closed:
            await _bounded(deadline, lambda: connection.invalidate(reason))


@asynccontextmanager
async def _claim(
    engine: AsyncEngine,
    space: int,
    key: str,
    *,
    wait: bool,
) -> AsyncGenerator[bool]:
    connection = await engine.connect()
    try:
        raw = await connection.get_raw_connection()
    except BaseException as error:
        await _close_before_raw(connection, error)
        raise
    driver = raw.driver_connection
    statement = "pg_advisory_lock" if wait else "pg_try_advisory_lock"
    try:
        result = await connection.scalar(
            text(f"SELECT {statement}(:space, hashtext(:key))"),
            {"space": space, "key": key},
        )
    except BaseException as error:
        await _poison_after_acquire(connection, raw, driver, error)
        raise
    claimed = wait or result is True
    body_error: BaseException | None = None
    try:
        yield claimed
    except BaseException as error:
        body_error = error
        raise
    finally:
        cleanup_error = await _finish(connection, raw, driver, space, key, claimed)
        if body_error is None and cleanup_error is not None:
            raise cleanup_error


class PgSingleFlight(SingleFlight):
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        async with _claim(self._engine, ANALYSIS_SPACE, key, wait=False) as claimed:
            yield claimed


class PgTurnLock(TurnLock):
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def hold(self, chat_id: str) -> AsyncGenerator[None]:
        async with _claim(self._engine, TURN_SPACE, chat_id, wait=True):
            yield
