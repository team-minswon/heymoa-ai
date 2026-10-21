from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["UnknownReferenceObserver"]


class UnknownReferenceObserver:
    """모델 답에 입력에 없는 번호가 섞여 그 답을 버린 횟수를 호출 지점(`call`)별로 셉니다.

    출력 스키마가 번호를 enum 으로 묶지 않아서, 예전에는 생성 단계에서 막히던 오답이 이제 재호출로
    이어집니다. 이 값이 오르면 그 호출 지점의 호출 수와 지연이 함께 늘어납니다.
    """

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._rejected = meter.create_counter("heymoa.model.unknown_reference")

    def register_call(self, call: str) -> None:
        """드문 사건의 계열을 0 으로 먼저 만듭니다. 첫 사건 때 생기면 `increase()` 가 그 표본을 놓칩니다."""
        self._rejected.add(0, {"call": call})

    def report_unknown(self, call: str) -> None:
        self._rejected.add(1, {"call": call})
