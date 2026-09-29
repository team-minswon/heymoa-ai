import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

__all__ = ["SWEEP_INTERVAL_SECONDS", "DeletedNoteSweepWorker"]

logger = logging.getLogger(__name__)

SWEEP_INTERVAL_SECONDS = 300.0
"""늦게 되살아난 행이 남는 최대 시간입니다. 노트 삭제 정리 p99 10분 목표 안에 듭니다."""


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
        self._service = service
        self._interval = interval_seconds
        self._sleep = sleep

    async def run(self) -> None:
        """취소될 때까지 돕니다. 한 주기의 실패는 다음 주기가 다시 합니다."""
        while True:
            try:
                await self._service.tick()
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "삭제된 노트 안전망 한 주기에 실패했습니다: error_type=%s",
                    type(error).__name__,
                )
            await self._sleep(self._interval)
