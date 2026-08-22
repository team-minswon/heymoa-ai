import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from heymoa.application.services.live_dispatch.models import DispatchTickReport


class DispatchService(Protocol):
    async def tick(self) -> DispatchTickReport: ...


class DispatchObserver(Protocol):
    def report(self, report: DispatchTickReport) -> None: ...

    def failure(self, error: BaseException) -> None: ...


class LiveDispatchWorker:
    def __init__(
        self,
        service: DispatchService,
        observer: DispatchObserver,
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
            try:
                report = await self._service.tick()
            except Exception as error:  # noqa: BLE001
                self._observer.failure(error)
            else:
                self._observer.report(report)
            await self._sleep(self._interval)
