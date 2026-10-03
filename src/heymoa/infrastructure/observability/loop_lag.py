"""이벤트 루프 지연 감시의 보고를 지표로 바꿉니다(APP-855)."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["LoopLagObserver"]


class LoopLagObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._lag_ms = (meter or metrics.get_meter(__name__)).create_histogram(
            "heymoa.event_loop.lag", unit="ms"
        )
        """루프가 막힌 시간입니다. 모든 lane 이 한 루프를 나눠 써서 1초 실시간 tick 이 이만큼 늦습니다."""

    def report_lag(self, seconds: float) -> None:
        self._lag_ms.record(seconds * 1000)
