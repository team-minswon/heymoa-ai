"""이벤트 루프 지연을 지표로 남깁니다."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["LoopLagObserver"]


class LoopLagObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._lag_ms = (meter or metrics.get_meter(__name__)).create_histogram(
            "heymoa.event_loop.lag", unit="ms"
        )

    def report_lag(self, seconds: float) -> None:
        self._lag_ms.record(seconds * 1000)
