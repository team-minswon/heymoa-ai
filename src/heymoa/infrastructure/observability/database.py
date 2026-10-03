"""DB 경계의 관측입니다. 목적(lane) · 메서드마다 연결을 기다린 시간과 쥔 시간, 번역한 오류를 셉니다."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.infrastructure.persistence.database.transaction import Purpose

__all__ = ["DatabaseMetrics"]


class DatabaseMetrics:
    """`Database` 의 `DatabaseReports` 구현입니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._wait = meter.create_histogram("heymoa.db.wait", unit="s")
        self._hold = meter.create_histogram("heymoa.db.hold", unit="s")
        self._errors = meter.create_counter("heymoa.db.errors")

    def report_wait(self, purpose: Purpose, method: str, seconds: float) -> None:
        self._wait.record(seconds, {"purpose": purpose.value, "method": method})

    def report_hold(self, purpose: Purpose, method: str, seconds: float) -> None:
        self._hold.record(seconds, {"purpose": purpose.value, "method": method})

    def report_error(self, purpose: Purpose, method: str, error: str) -> None:
        self._errors.add(1, {"purpose": purpose.value, "method": method, "error": error})
