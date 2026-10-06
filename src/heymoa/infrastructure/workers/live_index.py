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
        wake_relations: Callable[[], None] = lambda: None,
    ) -> None:
        self._service = service
        self._observer = observer
        self._interval = interval_seconds
        self._sleep = sleep
        self._wake_relations = wake_relations

    async def run(self) -> None:
        while True:
            try:
                report = await self._service.tick()
            except Exception as error:  # noqa: BLE001 — 한 주기의 실패가 작업을 멈추지 않습니다
                self._observer.report_failure(error)
            else:
                self._observer.report_tick(report)
                # 색인이 연 명제는 관계 판정 대기에 오르므로 관계 주기를 기다리지 않습니다
                if report.indexed_notes:
                    self._wake_relations()
            await self._sleep(self._interval)
