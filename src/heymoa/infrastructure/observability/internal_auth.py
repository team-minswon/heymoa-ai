"""내부 경로 호출자 확인의 거절을 지표로 남깁니다."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["InternalAuthObserver"]


class InternalAuthObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._rejected = (meter or metrics.get_meter(__name__)).create_counter(
            "heymoa.internal_auth.rejected"
        )

    def report_rejected(self, route: str, reason: str, blocked: bool) -> None:
        self._rejected.add(1, {"route": route, "reason": reason, "blocked": blocked})
