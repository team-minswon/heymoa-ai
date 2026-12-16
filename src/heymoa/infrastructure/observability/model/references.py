from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["UnknownReferenceObserver"]


class UnknownReferenceObserver:
    """모델 답에 입력에 없는 번호가 섞인 횟수를 호출 지점(`call`)별로 셉니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._rejected = meter.create_counter("heymoa.model.unknown_reference")

    def register_call(self, call: str) -> None:
        """호출 지점의 계열을 0으로 미리 만듭니다."""
        self._rejected.add(0, {"call": call})

    def report_unknown(self, call: str) -> None:
        self._rejected.add(1, {"call": call})
