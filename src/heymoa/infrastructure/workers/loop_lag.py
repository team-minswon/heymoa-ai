"""이벤트 루프 지연을 재고, 지연이 클 때 분석 큐가 새 메시지를 받지 않게 합니다(APP-855).

프로세스 하나의 루프에서 모든 lane 이 돌아, CPU 를 오래 쥐는 작업이 생기면 1초 실시간 tick 과 채팅이
그만큼 늦습니다. 루프가 막힌 동안 새 분석을 받으면 막힘이 길어지므로 받기를 잠시 멈춥니다.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["LoopLagMonitor"]

PROBE_SECONDS = 0.1
"""지연을 재는 주기입니다. 짧을수록 막힘을 빨리 보고, 재는 일 자체는 잠깐 깨는 것뿐이라 거의 공짜입니다."""


class LoopLagMonitor:
    def __init__(
        self,
        max_lag_seconds: float,
        *,
        meter: Meter | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_lag = max_lag_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._lag = 0.0
        self._lag_ms = (meter or metrics.get_meter(__name__)).create_histogram(
            "heymoa.event_loop.lag", unit="ms"
        )

    async def run(self) -> None:
        """잠든 시간이 주기보다 얼마나 길었는지가 그 사이 루프가 막힌 시간입니다."""
        while True:
            started = self._monotonic()
            await self._sleep(PROBE_SECONDS)
            self._lag = max(0.0, self._monotonic() - started - PROBE_SECONDS)
            self._lag_ms.record(self._lag * 1000)

    async def wait_for_room(self) -> None:
        """지연이 문턱 아래로 내려올 때까지 기다립니다. 받은 메시지의 처리는 막지 않습니다."""
        while self._lag > self._max_lag:
            await self._sleep(PROBE_SECONDS)
