import asyncio
import logging
from typing import Any

import pytest

from heymoa.application.interfaces.storage import StorageUnavailableError
from heymoa.infrastructure.workers.deleted_note_sweep import DeletedNoteSweepWorker


class Flaky:
    def __init__(self) -> None:
        self.ticks = 0

    async def tick(self) -> None:
        self.ticks += 1
        if self.ticks == 1:
            raise ConnectionError("db down")


async def test_한_주기가_실패해도_다음_주기가_돕니다(caplog: Any) -> None:
    service = Flaky()
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    worker = DeletedNoteSweepWorker(service, interval_seconds=300.0, sleep=sleep)
    with caplog.at_level(logging.WARNING), pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert (service.ticks, sleeps) == (2, [300.0, 300.0])
    assert "ConnectionError" in caplog.text


class Failing:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def tick(self) -> None:
        raise self.error


async def _run_cycles(service: Any, cycles: int) -> None:
    sleeps = 0

    async def sleep(seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == cycles:
            raise asyncio.CancelledError

    worker = DeletedNoteSweepWorker(service, interval_seconds=300.0, sleep=sleep)
    with pytest.raises(asyncio.CancelledError):
        await worker.run()


async def test_DB_가_안_닿는_동안은_첫_주기만_WARNING_입니다(caplog: Any) -> None:
    down = StorageUnavailableError("DB 에 닿지 못했습니다")

    with caplog.at_level(logging.INFO):
        await _run_cycles(Failing(down), cycles=3)

    assert [r.levelno for r in caplog.records] == [logging.WARNING]


async def test_분류하지_못한_실패는_위치와_함께_ERROR_입니다(caplog: Any) -> None:
    with caplog.at_level(logging.INFO):
        await _run_cycles(Failing(KeyError("note_id")), cycles=1)

    [record] = caplog.records
    assert (record.levelno, "where=" in record.getMessage()) == (logging.ERROR, True)
