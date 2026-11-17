import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from heymoa.application.services.live_dispatch.live_index_service import IndexTickReport


class IndexService(Protocol):
    async def tick(self) -> IndexTickReport: ...


class IndexObserver(Protocol):
    def report_tick(self, report: IndexTickReport) -> None: ...

    def report_failure(self, error: BaseException) -> None: ...


class LiveIndexWorker:
    """실시간 cycle 밖에서 색인을 따라잡는 주기 작업입니다."""

    def __init__(
        self,
        service: IndexService,
        observer: IndexObserver,
        *,
        interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        wake_link: Callable[[], None] = lambda: None,
    ) -> None:
        self._service = service
        self._observer = observer
        self._interval = interval_seconds
        self._sleep = sleep
        self._wake_link = wake_link

    async def run(self) -> None:
        while True:
            try:
                report = await self._service.tick()
            except Exception as error:  # noqa: BLE001
                self._observer.report_failure(error)
            else:
                self._observer.report_tick(report)
                if report.indexed_notes:
                    self._wake_link()
            await self._sleep(self._interval)
