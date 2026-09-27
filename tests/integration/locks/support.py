import asyncio
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

ANALYSIS_ID = "01JLOCK000001"
CHAT_ID = "0K9GVJT2C4Q2A"


async def backend_pid(engine: AsyncEngine) -> int:
    async with engine.connect() as connection:
        pid = await connection.scalar(text("SELECT pg_backend_pid()"))
    assert isinstance(pid, int)
    return pid


async def terminate_backend(engine: AsyncEngine, pid: int) -> None:
    async with engine.connect() as connection:
        terminated = await connection.scalar(
            text("SELECT pg_terminate_backend(:pid)"), {"pid": pid}
        )
    assert terminated is True


def pause_after_statement(
    monkeypatch: pytest.MonkeyPatch,
    needle: str,
) -> asyncio.Event:
    reached = asyncio.Event()
    never = asyncio.Event()
    tripped = False
    original_scalar = AsyncConnection.scalar
    original_execute = AsyncConnection.execute

    async def scalar(connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal tripped
        result = await original_scalar(connection, statement, *args, **kwargs)
        if needle in str(statement) and not tripped:
            tripped = True
            reached.set()
            await never.wait()
        return result

    async def execute(
        connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        nonlocal tripped
        result = await original_execute(connection, statement, *args, **kwargs)
        if needle in str(statement) and not tripped:
            tripped = True
            reached.set()
            await never.wait()
        return result

    monkeypatch.setattr(AsyncConnection, "scalar", scalar)
    monkeypatch.setattr(AsyncConnection, "execute", execute)
    return reached


def fail_unlock(monkeypatch: pytest.MonkeyPatch, failure: object) -> None:
    original_scalar = AsyncConnection.scalar
    original_execute = AsyncConnection.execute
    tripped = False

    async def scalar(connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal tripped
        if "pg_advisory_unlock" in str(statement) and not tripped:
            tripped = True
            if isinstance(failure, BaseException):
                raise failure
            return failure
        return await original_scalar(connection, statement, *args, **kwargs)

    async def execute(
        connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        nonlocal tripped
        if "pg_advisory_unlock" in str(statement) and not tripped:
            tripped = True
            if isinstance(failure, BaseException):
                raise failure
            return await original_execute(connection, text("SELECT false"))
        return await original_execute(connection, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncConnection, "scalar", scalar)
    monkeypatch.setattr(AsyncConnection, "execute", execute)


def fail_invalidate(monkeypatch: pytest.MonkeyPatch, failure: BaseException | None) -> None:
    never = asyncio.Event()

    async def invalidate(connection: AsyncConnection, reason: BaseException | None = None) -> None:
        if failure is not None:
            raise failure
        await never.wait()

    monkeypatch.setattr(AsyncConnection, "invalidate", invalidate)


async def fail_driver_close(
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
) -> None:
    async with engine.connect() as connection:
        raw = await connection.get_raw_connection()
        driver = raw.driver_connection
        assert driver is not None
        driver_type = type(driver)
    original = driver_type.close
    tripped = False

    def close(driver: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal tripped
        if not tripped:
            tripped = True
            raise failure
        return original(driver, *args, **kwargs)

    monkeypatch.setattr(driver_type, "close", close)


def raise_after_statement(
    monkeypatch: pytest.MonkeyPatch, needle: str, failure: BaseException
) -> None:
    original_scalar = AsyncConnection.scalar
    original_execute = AsyncConnection.execute
    tripped = False

    async def scalar(connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal tripped
        result = await original_scalar(connection, statement, *args, **kwargs)
        if needle in str(statement) and not tripped:
            tripped = True
            raise failure
        return result

    async def execute(
        connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        nonlocal tripped
        result = await original_execute(connection, statement, *args, **kwargs)
        if needle in str(statement) and not tripped:
            tripped = True
            raise failure
        return result

    monkeypatch.setattr(AsyncConnection, "scalar", scalar)
    monkeypatch.setattr(AsyncConnection, "execute", execute)


def hang_before_statement(monkeypatch: pytest.MonkeyPatch, needle: str) -> None:
    """문장을 보내기 전에 멈춥니다. 잠금이 아직 서버에 남아 있는 판입니다."""
    never = asyncio.Event()
    original_scalar = AsyncConnection.scalar

    async def scalar(connection: AsyncConnection, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if needle in str(statement):
            await never.wait()
        return await original_scalar(connection, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncConnection, "scalar", scalar)
