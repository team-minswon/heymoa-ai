"""이벤트 루프 지연 감시입니다. 시계와 잠은 손으로 넘깁니다."""

import asyncio

import pytest

from heymoa.infrastructure.workers.loop_lag import LoopLagMonitor


class _Clock:
    """잠이 들 때마다 시계를 `PROBE_SECONDS + 막힘` 만큼 넘깁니다."""

    def __init__(self, *stalls: float) -> None:
        self.now = 0.0
        self._stalls = list(stalls)

    async def sleep(self, seconds: float) -> None:
        if not self._stalls:
            await asyncio.Event().wait()
        self.now += seconds + self._stalls.pop(0)
        await asyncio.sleep(0)

    def monotonic(self) -> float:
        return self.now


def _monitor(clock: _Clock, max_lag: float = 0.5) -> LoopLagMonitor:
    return LoopLagMonitor(max_lag, sleep=clock.sleep, monotonic=clock.monotonic)


async def _run_until_idle(monitor: LoopLagMonitor) -> None:
    task = asyncio.create_task(monitor.run())
    for _ in range(10):
        await asyncio.sleep(0)
    task.cancel()


async def test_막힘이_문턱_아래면_받아도_됩니다() -> None:
    clock = _Clock(0.2)
    monitor = _monitor(clock)
    await _run_until_idle(monitor)
    assert monitor.has_room()


async def test_막힘이_문턱을_넘으면_새로_받지_않습니다() -> None:
    clock = _Clock(1.0)
    monitor = _monitor(clock)
    await _run_until_idle(monitor)
    assert not monitor.has_room()


async def test_막혔다가_풀리면_다시_받아도_됩니다() -> None:
    clock = _Clock(1.0, 0.0)
    monitor = _monitor(clock)
    await _run_until_idle(monitor)
    assert monitor.has_room()


async def _reported(*stalls: float) -> list[float]:
    """막힘을 차례로 겪은 뒤 감시가 보고한 지연입니다."""
    reported: list[float] = []
    clock = _Clock(*stalls)
    monitor = LoopLagMonitor(
        0.5, report_lag=reported.append, sleep=clock.sleep, monotonic=clock.monotonic
    )
    await _run_until_idle(monitor)
    return reported


async def test_일찍_깨어나도_지연을_음수로_보고하지_않습니다() -> None:
    assert await _reported(-0.05) == [0.0]


async def test_막힌_시간을_초로_보고합니다() -> None:
    assert await _reported(0.3) == [pytest.approx(0.3)]
