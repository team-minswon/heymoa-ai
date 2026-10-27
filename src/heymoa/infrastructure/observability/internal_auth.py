"""내부 경로 호출자 확인의 거절을 지표로 바꿉니다(APP-1367)."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["InternalAuthObserver"]


class InternalAuthObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._rejected = (meter or metrics.get_meter(__name__)).create_counter(
            "heymoa.internal_auth.rejected"
        )
        """`blocked=false` 가 0 이 된 것을 보고 `INTERNAL_AUTH_ENFORCED` 를 켭니다."""

    def report_rejected(self, route: str, reason: str, blocked: bool) -> None:
        self._rejected.add(1, {"route": route, "reason": reason, "blocked": blocked})
