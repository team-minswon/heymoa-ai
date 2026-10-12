import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.agendas.live_settle_service import AgendaTickReport

__all__ = ["LiveAgendasObserver"]

logger = logging.getLogger(__name__)


class LiveAgendasObserver:
    """회의 중 안건 확정 주기의 결과·실패·소요 시간을 지표로 남깁니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._settled = self._meter.create_counter("heymoa.live_agendas.settled")
        self._failures = self._meter.create_counter("heymoa.live_agendas.failure")
        self._duration = self._meter.create_histogram("heymoa.live_agendas.duration", unit="ms")

    def report_tick(self, report: AgendaTickReport) -> None:
        try:
            self._settled.add(report.settled)
            for error_type in report.failures:
                self._failures.add(1, {"stage": "note", "error_type": error_type})
            if report.due:
                outcome = "failure" if report.failures else "success"
                self._duration.record(report.elapsed_ms, {"outcome": outcome})
                logger.info(
                    "회의 중 안건 확정: due=%s settled=%s failed=%s",
                    report.due,
                    report.settled,
                    len(report.failures),
                )
        except Exception as error:  # noqa: BLE001
            logger.debug("안건 확정 지표를 남기지 못했습니다: error_type=%s", type(error).__name__)

    def report_failure(self, error: BaseException, elapsed_ms: float) -> None:
        """관측이 실패해도 작업을 멈추지 않습니다. 이 호출이 올리면 워커 task 가 끝납니다."""
        try:
            self._failures.add(1, {"stage": "tick", "error_type": type(error).__name__})
            self._duration.record(elapsed_ms, {"outcome": "failure"})
            logger.warning("회의 중 안건 확정 주기 실패: error_type=%s", type(error).__name__)
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "안건 확정 주기 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )
