import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from heymoa.application.services.live_link.link_service import LinkTickReport, LiveLinkService

__all__ = ["LiveLinkWorker"]


class LinkObserver(Protocol):
    def report_tick(self, report: LinkTickReport) -> None: ...

    def report_failure(self, error: BaseException, elapsed_ms: float) -> None: ...


class LiveLinkWorker:
    """회의 중 연결(안건 ∥ 관계)을 할 차례인 회의를 주기로 집습니다. 분류 cycle 밖에서 돌아 분류를 막지 않습니다.

    `sleep` 은 색인이 끝난 회의의 마지막 명제를 넣으면 깨는 대기입니다. 회의 끝 마무리가 폴링 간격을 기다리지 않습니다.
    """

    def __init__(
        self,
        service: LiveLinkService,
        observer: LinkObserver,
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
