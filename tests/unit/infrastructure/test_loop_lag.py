"""이벤트 루프 지연 감시입니다. 시계와 잠은 손으로 넘깁니다."""

import asyncio

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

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
    meter = MeterProvider(metric_readers=[InMemoryMetricReader()]).get_meter("t")
    return LoopLagMonitor(max_lag, meter=meter, sleep=clock.sleep, monotonic=clock.monotonic)


async def _run_until_idle(monitor: LoopLagMonitor) -> None:
    task = asyncio.create_task(monitor.run())
    for _ in range(10):
        await asyncio.sleep(0)
    task.cancel()


async def test_막힘이_문턱_아래면_기다리지_않습니다() -> None:
    clock = _Clock(0.2)
    monitor = _monitor(clock)
    await _run_until_idle(monitor)
    await asyncio.wait_for(monitor.wait_for_room(), timeout=1)


async def test_막힘이_문턱을_넘으면_내려올_때까지_기다립니다() -> None:
    clock = _Clock(1.0)
    monitor = _monitor(clock)
    await _run_until_idle(monitor)
    waiting = asyncio.create_task(monitor.wait_for_room())
    await asyncio.sleep(0.05)
    assert not waiting.done()
    waiting.cancel()
