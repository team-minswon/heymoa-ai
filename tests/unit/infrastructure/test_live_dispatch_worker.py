import asyncio
from collections.abc import Awaitable, Callable

import pytest

from heymoa.application.services.live_dispatch.models import DispatchTickReport
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker


class ScriptedService:
    def __init__(self, steps: list[DispatchTickReport | BaseException]) -> None:
        self.steps = steps
        self.calls = 0

    async def tick(self) -> DispatchTickReport:
        self.calls += 1
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class RecordingObserver:
    def __init__(self) -> None:
        self.reports: list[DispatchTickReport] = []
        self.failures: list[str] = []

    def report(self, report: DispatchTickReport) -> None:
        self.reports.append(report)

    def failure(self, error: BaseException) -> None:
        self.failures.append(type(error).__name__)


def stop_after(calls: int) -> tuple[Callable[[float], Awaitable[None]], list[float]]:
    intervals: list[float] = []

    async def sleep(interval: float) -> None:
        intervals.append(interval)
        if len(intervals) == calls:
            raise asyncio.CancelledError

    return sleep, intervals


async def test_tick_하나가_실패해도_다음_tick을_계속합니다() -> None:
    empty = DispatchTickReport()
    service = ScriptedService([RuntimeError("실패"), empty])
    observer = RecordingObserver()
    sleep, intervals = stop_after(2)
    worker = LiveDispatchWorker(service, observer, interval_seconds=1.5, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.calls == 2
    assert observer.failures == ["RuntimeError"]
    assert observer.reports == [empty]
    assert intervals == [1.5, 1.5]


async def test_tick_자체의_cancellation은_재시도하지_않고_전파합니다() -> None:
    service = ScriptedService([asyncio.CancelledError()])
    observer = RecordingObserver()
    sleep, intervals = stop_after(1)
    worker = LiveDispatchWorker(service, observer, interval_seconds=1.0, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.calls == 1
    assert observer.failures == []
    assert observer.reports == []
    assert intervals == []
