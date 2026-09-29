import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from heymoa.application.services.boundaries import on_error

__all__ = ["SWEEP_INTERVAL_SECONDS", "DeletedNoteSweepWorker"]

SWEEP_INTERVAL_SECONDS = 300.0
"""늦게 되살아난 행이 남는 최대 시간입니다. 노트 삭제 정리 p99 10분 목표 안에 듭니다."""

_DB_UNREACHABLE = (OSError, OperationalError, InterfaceError, PoolTimeoutError)
"""DB 가 잠깐 안 닿는 실패입니다. 다음 주기가 같은 일을 다시 합니다."""


class SweepService(Protocol):
    async def tick(self) -> None: ...


class DeletedNoteSweepWorker:
    def __init__(
        self,
        service: SweepService,
        *,
        interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._tick = on_error(retry=_DB_UNREACHABLE)(service.tick)
        self._interval = interval_seconds
        self._sleep = sleep

    async def run(self) -> None:
        """취소될 때까지 돕니다. 한 주기의 실패는 그 주기에서 멈추고 다음 주기가 다시 합니다."""
        while True:
            await self._tick()
            await self._sleep(self._interval)
