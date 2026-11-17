import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from heymoa.application.services.live_dispatch.reports import DispatchTickReport
from heymoa.application.services.repeated_failures import RepeatedFailureLog

logger = logging.getLogger(__name__)


class DispatchService(Protocol):
    def open_slots(self) -> AbstractAsyncContextManager[None]: ...

    async def tick(self) -> DispatchTickReport: ...

    async def resume_auth_blocked(self) -> int: ...


class DispatchObserver(Protocol):
    def report_tick(self, report: DispatchTickReport) -> None: ...

    def report_failure(self, error: BaseException) -> None: ...


class LiveDispatchWorker:
    def __init__(
        self,
        service: DispatchService,
        observer: DispatchObserver,
        *,
        interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        wake_index: Callable[[], None] = lambda: None,
    ) -> None:
        self._service = service
        self._observer = observer
        self._interval = interval_seconds
        self._sleep = sleep
        self._wake_index = wake_index
        self._resume_pending = True
        self._resume_log = RepeatedFailureLog(
            logger,
            "인증 차단 lane 을 되살리지 못했습니다",
            level_of=lambda _: logging.ERROR,
            monotonic=time.monotonic,
        )

    async def run(self) -> None:
        self._resume_pending = True
        async with self._service.open_slots():
            while True:
                if self._resume_pending:
                    self._resume_pending = not await self._resume_auth_blocked()
                try:
                    report = await self._service.tick()
                except Exception as error:  # noqa: BLE001
                    self._observer.report_failure(error)
                else:
                    self._observer.report_tick(report)
                    if report.has_closed_meeting():
                        self._wake_index()
                await self._sleep(self._interval)

    async def _resume_auth_blocked(self) -> bool:
        """기동할 때 자격 증명 때문에 막힌 lane 을 되살립니다.

        Returns:
            되살리기가 실패 없이 끝났으면 True 입니다.
        """
        try:
            resumed = await self._service.resume_auth_blocked()
        except Exception as error:  # noqa: BLE001
            self._resume_log.record(_RESUME, error)
            return False
        self._resume_log.clear(_RESUME)
        if resumed:
            logger.info("인증 차단 lane 을 되살렸습니다: count=%d", resumed)
        return True


_RESUME = "resume_auth_blocked"
