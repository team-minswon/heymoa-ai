import asyncio
import logging
from typing import Any

import pytest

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
