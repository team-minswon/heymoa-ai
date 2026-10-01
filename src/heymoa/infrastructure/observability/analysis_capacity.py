from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["AnalysisCapacityObserver"]


class AnalysisCapacityObserver:
    def __init__(self, pool: str, meter: Meter | None = None) -> None:
        """`pool` 은 어느 분석 종류의 자리인지입니다(`meeting`·`project`)."""
        self._pool = pool
        meter = meter or metrics.get_meter(__name__)
        self._claims = meter.create_counter("heymoa.analysis.capacity")

    def report_claim(self, available: bool) -> None:
        self._claims.add(1, {"available": available, "pool": self._pool})
