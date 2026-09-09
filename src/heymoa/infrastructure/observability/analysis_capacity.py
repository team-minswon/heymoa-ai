from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["AnalysisCapacityObserver"]


class AnalysisCapacityObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._claims = meter.create_counter("heymoa.analysis.capacity")

    def report_claim(self, available: bool) -> None:
        self._claims.add(1, {"available": available})
