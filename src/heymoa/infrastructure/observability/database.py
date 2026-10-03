"""DB 경계의 관측입니다. 목적(lane) · 메서드마다 연결을 기다린 시간과 쥔 시간, 번역한 오류를 셉니다."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.infrastructure.persistence.database.gateway import Outcome
from heymoa.infrastructure.persistence.database.transaction import Purpose

__all__ = ["DatabaseMetrics"]


class DatabaseMetrics:
    """`Database` 의 `DatabaseReports` 구현입니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._wait = meter.create_histogram("heymoa.db.wait", unit="s")
        self._hold = meter.create_histogram("heymoa.db.hold", unit="s")
        self._errors = meter.create_counter("heymoa.db.errors")

    def report_wait(self, purpose: Purpose, method: str, seconds: float, outcome: Outcome) -> None:
        self._wait.record(seconds, _labels(purpose, method, outcome))

    def report_hold(self, purpose: Purpose, method: str, seconds: float, outcome: Outcome) -> None:
        self._hold.record(seconds, _labels(purpose, method, outcome))

    def report_error(self, purpose: Purpose, method: str, error: str) -> None:
        self._errors.add(1, {"purpose": purpose.value, "method": method, "error_type": error})


def _labels(purpose: Purpose, method: str, outcome: Outcome) -> dict[str, str]:
    return {"purpose": purpose.value, "method": method, "outcome": outcome.value}
