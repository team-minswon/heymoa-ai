import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from heymoa.application.services.relations.live_relation_service import RelationTickReport

__all__ = ["LiveRelationWorker"]


class RelationService(Protocol):
    def open_slots(self) -> AbstractAsyncContextManager[None]: ...

    async def tick(self) -> RelationTickReport: ...


class RelationObserver(Protocol):
    def report_tick(self, report: RelationTickReport) -> None: ...

    def report_failure(self, error: BaseException) -> None: ...


class LiveRelationWorker:
    """실시간 관계 흐름의 자리를 열어 두고, 판정 안 받은 명제가 남은 회의를 주기로 집습니다.

    분류 cycle 이 주는 신호도 이 자리에서 돕니다. 자리가 닫히면(종료) 도는 흐름은 취소되고, 판정받은
    것으로 안 적힌 도착은 다음 기동의 폴링이 잇습니다.
    """

    def __init__(
        self,
        service: RelationService,
        observer: RelationObserver,
        *,
        interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._service = service
        self._observer = observer
        self._interval = interval_seconds
        self._sleep = sleep

    async def run(self) -> None:
        async with self._service.open_slots():
            while True:
                try:
                    report = await self._service.tick()
                except Exception as error:  # noqa: BLE001 — 한 주기의 실패가 작업을 멈추지 않습니다
                    self._observer.report_failure(error)
                else:
                    self._observer.report_tick(report)
                await self._sleep(self._interval)
