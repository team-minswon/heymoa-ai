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
        # 같은 이유로 이어진 실패는 처음 한 번만 남깁니다. 1초 루프라 접지 않으면 경보가 묻힙니다.
        self._resume_log = RepeatedFailureLog(
            logger,
            "인증 차단 lane 을 되살리지 못했습니다",
            level_of=lambda _: logging.ERROR,
            monotonic=time.monotonic,
        )

    async def run(self) -> None:
        self._resume_pending = True
        # tick 이 느린 회의를 기다리지 않게, 워커가 사는 동안 cycle 을 받아 둘 자리를 엽니다.
        async with self._service.open_slots():
            while True:
                # 성공할 때까지 매 tick 다시 봅니다. 한 번 실패하고 접으면 그 회의들은
                # 다음 재기동까지 안 돌아옵니다 — 폴링이 ACTIVE 만 고르기 때문입니다.
                if self._resume_pending:
                    self._resume_pending = not await self._resume_auth_blocked()
                try:
                    report = await self._service.tick()
                except Exception as error:  # noqa: BLE001
                    self._observer.report_failure(error)
                else:
                    self._observer.report_tick(report)
                    # 끝난 회의의 마지막 명제는 색인 주기를 기다리지 않고 바로 색인합니다
                    if report.has_closed_meeting():
                        self._wake_index()
                await self._sleep(self._interval)

    async def _resume_auth_blocked(self) -> bool:
        """자격 증명이 고쳐졌다는 신호가 재기동입니다. 되살렸으면 참입니다.

        여기서 안 되살리면 영영 안 돌아옵니다. 폴링은 `ACTIVE` 만 고르고, discovery 로
        다시 들어와도 lane 이 막혀 있으면 바로 돌아섭니다.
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
