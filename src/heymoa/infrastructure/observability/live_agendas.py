import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.agendas.live_settle_service import AgendaTickReport

__all__ = ["LiveAgendasObserver"]

logger = logging.getLogger(__name__)


class LiveAgendasObserver:
    """회의 중 안건 확정 주기의 결과·실패·소요 시간을 지표로 남깁니다.

    주기 실패 로그는 종류가 바뀔 때만 냅니다. 5 초 주기라 같은 실패를 매번 내면 진짜 신호가 묻히고, 횟수는 지표가 셉니다.
    """

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._settled = self._meter.create_counter("heymoa.live_agendas.settled")
        self._failures = self._meter.create_counter("heymoa.live_agendas.failure")
        self._duration = self._meter.create_histogram("heymoa.live_agendas.duration", unit="ms")
        self._failing: str | None = None
        """마지막으로 로그를 낸 주기 실패 종류입니다. 주기가 성공하면 비웁니다."""
        self._note_failing: set[str] = set()
        """지난 주기에 회의 단위로 난 실패 종류입니다. 새로 난 종류만 로그를 냅니다."""

    def report_tick(self, report: AgendaTickReport) -> None:
        try:
            self._failing = None
            self._settled.add(report.settled)
            for error_type in report.failures:
                self._failures.add(1, {"stage": "note", "error_type": error_type})
            for error_type in set(report.failures) - self._note_failing:
                logger.warning("회의 중 안건 확정 회의 실패: error_type=%s", error_type)
            self._note_failing = set(report.failures)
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
            error_type = type(error).__name__
            self._failures.add(1, {"stage": "tick", "error_type": error_type})
            self._duration.record(elapsed_ms, {"outcome": "failure"})
            if self._failing != error_type:
                logger.warning("회의 중 안건 확정 주기 실패: error_type=%s", error_type)
            self._failing = error_type
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "안건 확정 주기 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )
