import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from heymoa.application.services.agendas.live_settle_service import (
    AgendaTickReport,
    LiveAgendaSettleService,
)

__all__ = ["LiveAgendaWorker"]


class AgendaObserver(Protocol):
    def report_tick(self, report: AgendaTickReport) -> None: ...

    def report_failure(self, error: BaseException, elapsed_ms: float) -> None: ...


class LiveAgendaWorker:
    """회의 중 안건 확정을 할 때가 된 회의를 주기로 집습니다. 분류 cycle 밖에서 돌아 분류를 막지 않습니다."""

    def __init__(
        self,
        service: LiveAgendaSettleService,
        observer: AgendaObserver,
        *,
        interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._service = service
        self._observer = observer
        self._interval = interval_seconds
        self._sleep = sleep

    async def run(self) -> None:
        while True:
            started = time.monotonic()
            try:
                report = await self._service.tick()
            except Exception as error:  # noqa: BLE001 — 한 주기의 실패가 작업을 멈추지 않습니다
                self._observer.report_failure(error, (time.monotonic() - started) * 1000)
            else:
                self._observer.report_tick(report)
            await self._sleep(self._interval)
