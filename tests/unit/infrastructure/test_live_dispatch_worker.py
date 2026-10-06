import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import pytest

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch.reports import DispatchNoteReport, DispatchTickReport
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker


class ScriptedService:
    def __init__(
        self,
        steps: list[DispatchTickReport | BaseException],
        *,
        resumed: list[int | BaseException] | None = None,
    ) -> None:
        self.steps = steps
        self.calls = 0
        self.serving_ticks: list[bool] = []
        self._serving = False
        self.resume_calls = 0
        self._resumed = resumed if resumed is not None else [0]

    async def resume_auth_blocked(self) -> int:
        self.resume_calls += 1
        step = self._resumed.pop(0) if len(self._resumed) > 1 else self._resumed[0]
        if isinstance(step, BaseException):
            raise step
        return step

    @asynccontextmanager
    async def open_slots(self) -> AsyncIterator[None]:
        self._serving = True
        try:
            yield
        finally:
            self._serving = False

    async def tick(self) -> DispatchTickReport:
        self.calls += 1
        self.serving_ticks.append(self._serving)
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class RecordingObserver:
    def __init__(self) -> None:
        self.reports: list[DispatchTickReport] = []
        self.failures: list[str] = []

    def report_tick(self, report: DispatchTickReport) -> None:
        self.reports.append(report)

    def report_failure(self, error: BaseException) -> None:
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


async def test_기동_때_인증_차단_lane을_한_번_되살립니다() -> None:
    """**여기서 안 되살리면 영영 안 돌아옵니다.** 폴링은 `ACTIVE`만 고릅니다."""
    service = ScriptedService([DispatchTickReport(), DispatchTickReport()], resumed=[3])
    sleep, _ = stop_after(2)
    worker = LiveDispatchWorker(service, RecordingObserver(), interval_seconds=1.0, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.resume_calls == 1


async def test_되살리기_실패는_폴링을_막지_않습니다() -> None:
    """자격 증명 복구가 안 되는 것과 lane 이 아예 안 도는 것은 다릅니다."""
    service = ScriptedService([DispatchTickReport()], resumed=[RuntimeError("db down")])
    sleep, _ = stop_after(1)
    worker = LiveDispatchWorker(service, RecordingObserver(), interval_seconds=1.0, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.calls == 1


async def test_되살리기가_실패하면_성공할_때까지_다시_시도합니다() -> None:
    """**한 번 실패하고 접으면 그 회의들은 다음 재기동까지 안 돌아옵니다.**"""
    service = ScriptedService(
        [DispatchTickReport(), DispatchTickReport()],
        resumed=[RuntimeError("db down"), 2, 0],
    )
    sleep, _ = stop_after(2)
    worker = LiveDispatchWorker(service, RecordingObserver(), interval_seconds=1.0, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.resume_calls == 2


async def test_되살리기가_성공하면_다시_부르지_않습니다() -> None:
    service = ScriptedService(
        [DispatchTickReport(), DispatchTickReport()], resumed=[1, RuntimeError("불려선 안 됨")]
    )
    sleep, _ = stop_after(2)
    worker = LiveDispatchWorker(service, RecordingObserver(), interval_seconds=1.0, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.resume_calls == 1


async def test_tick_은_워커가_사는_동안_열린_자리_안에서_돕니다() -> None:
    """자리 밖에서 돌면 tick 이 회의를 전부 기다려 가장 느린 cycle 이 tick 길이가 됩니다."""
    service = ScriptedService([DispatchTickReport(), DispatchTickReport()])
    sleep, _ = stop_after(2)
    worker = LiveDispatchWorker(service, RecordingObserver(), interval_seconds=1.0, sleep=sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert service.serving_ticks == [True, True]


async def test_되살리기가_같은_이유로_이어서_실패하면_오류는_한_번만_남깁니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DB 가 죽은 동안 1초 루프가 매번 ERROR 를 내면 경보가 로그에 묻힙니다."""
    service = ScriptedService([DispatchTickReport()] * 3, resumed=[RuntimeError("db down")])
    sleep, _ = stop_after(3)
    worker = LiveDispatchWorker(service, RecordingObserver(), interval_seconds=1.0, sleep=sleep)

    with caplog.at_level(logging.ERROR), pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert caplog.text.count("인증 차단 lane 을 되살리지 못했습니다") == 1


@pytest.mark.parametrize(
    ("gate", "status", "woken"),
    [
        (BatchGate.BOUNDARY, AttemptStatus.PROCESSED, 1),
        (BatchGate.TIME, AttemptStatus.PROCESSED, 0),
        (BatchGate.BOUNDARY, AttemptStatus.FAILED, 0),
    ],
)
async def test_회의_끝_경계를_처리한_tick_만_색인을_깨웁니다(
    gate: BatchGate, status: AttemptStatus, woken: int
) -> None:
    note = DispatchNoteReport(Tsid(1), gate=gate, attempt_status=status)
    service = ScriptedService([DispatchTickReport(notes=(note,))])
    wakes: list[None] = []
    sleep, _ = stop_after(1)
    worker = LiveDispatchWorker(
        service,
        RecordingObserver(),
        interval_seconds=1,
        sleep=sleep,
        wake_index=lambda: wakes.append(None),
    )

    with pytest.raises(asyncio.CancelledError):
        await worker.run()

    assert len(wakes) == woken
