"""DB 경계의 관측입니다. 메서드마다 연결을 기다린 시간과 쥔 시간, 번역한 오류를 셉니다."""

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.infrastructure.persistence.database.transaction_runner import TransactionResult

__all__ = ["OtelTransactionMetrics"]


class OtelTransactionMetrics:
    """`Database` 의 `DatabaseReports` 구현입니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._wait = meter.create_histogram("heymoa.db.wait", unit="s")
        self._hold = meter.create_histogram("heymoa.db.hold", unit="s")
        self._errors = meter.create_counter("heymoa.db.errors")

    def report_wait(self, method: str, seconds: float, outcome: TransactionResult) -> None:
        self._wait.record(seconds, {"method": method, "outcome": outcome.value})

    def report_hold(self, method: str, seconds: float, outcome: TransactionResult) -> None:
        self._hold.record(seconds, {"method": method, "outcome": outcome.value})

    def report_error(self, method: str, error: str) -> None:
        self._errors.add(1, {"method": method, "error_type": error})
