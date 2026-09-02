import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from heymoa.application.services.proposal_changes import FeedTickReport


class FeedService(Protocol):
    async def tick(self) -> FeedTickReport: ...


class FeedObserver(Protocol):
    def report_tick(self, report: FeedTickReport) -> None: ...

    def report_failure(self, error: BaseException) -> None: ...


class ProposalChangeWorker:
    """dispatch 와 **다른 주기로 따로 돕니다.** 피드 실패가 분류를 끊으면 안 됩니다."""

    def __init__(
        self,
        service: FeedService,
        observer: FeedObserver,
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
                self._observer.report_failure(error)
            else:
                self._observer.report_tick(report)
            await self._sleep(self._interval)
