import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

from heymoa.application.services.live_dispatch.models import DispatchTickReport

logger = logging.getLogger(__name__)


class DispatchService(Protocol):
    async def tick(self) -> DispatchTickReport: ...

    async def resume_auth_blocked(self) -> int: ...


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
        await self._resume_auth_blocked()
        while True:
            try:
                report = await self._service.tick()
            except Exception as error:  # noqa: BLE001
                self._observer.failure(error)
            else:
                self._observer.report(report)
            await self._sleep(self._interval)

    async def _resume_auth_blocked(self) -> None:
        """자격 증명이 고쳐졌다는 신호가 재기동입니다.

        **여기서 안 되살리면 영영 안 돌아옵니다.** 폴링은 `ACTIVE` 만 고르고, discovery 로
        다시 들어와도 lane 이 막혀 있으면 바로 돌아섭니다.
        """
        try:
            resumed = await self._service.resume_auth_blocked()
        except Exception as error:  # noqa: BLE001
            logger.error(
                "인증 차단 lane 을 되살리지 못했습니다: error_type=%s", type(error).__name__
            )
            return
        if resumed:
            logger.info("인증 차단 lane 을 되살렸습니다: count=%d", resumed)
