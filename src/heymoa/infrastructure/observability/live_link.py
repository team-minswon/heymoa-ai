import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.live_link.link_service import LinkTickReport

__all__ = ["LiveLinkObserver"]

logger = logging.getLogger(__name__)


class LiveLinkObserver:
    """회의 중 연결 주기의 thread 별 실행·실패·소요 시간을 지표로 남깁니다.

    실패 로그는 종류가 바뀔 때만 냅니다. 5 초 주기라 같은 실패를 매번 내면 진짜 신호가 묻히고, 횟수는 지표가 셉니다.
    """

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._runs = self._meter.create_counter("heymoa.live_link.runs")
        self._closed = self._meter.create_counter("heymoa.live_link.closed")
        self._failures = self._meter.create_counter("heymoa.live_link.failure")
        self._duration = self._meter.create_histogram("heymoa.live_link.duration", unit="ms")
        self._failing: str | None = None
        self._note_failing: set[str] = set()

    def report_tick(self, report: LinkTickReport) -> None:
        try:
            self._failing = None
            self._runs.add(report.agenda_runs, {"thread": "agenda"})
            self._runs.add(report.relation_runs, {"thread": "relation"})
            self._closed.add(report.closed)
            for failure in report.failures:
                thread, _, error_type = failure.partition(":")
                self._failures.add(1, {"stage": thread, "error_type": error_type})
            for failure in set(report.failures) - self._note_failing:
                logger.warning("회의 중 연결 실패: %s", failure)
            self._note_failing = set(report.failures)
            if report.due:
                outcome = "failure" if report.failures else "success"
                self._duration.record(report.elapsed_ms, {"outcome": outcome})
                logger.info(
                    "회의 중 연결: due=%s agenda=%s relation=%s closed=%s failed=%s",
                    report.due,
                    report.agenda_runs,
                    report.relation_runs,
                    report.closed,
                    len(report.failures),
                )
        except Exception as error:  # noqa: BLE001
            logger.debug("연결 지표를 남기지 못했습니다: error_type=%s", type(error).__name__)

    def report_failure(self, error: BaseException, elapsed_ms: float) -> None:
        """관측이 실패해도 작업을 멈추지 않습니다. 이 호출이 올리면 워커 task 가 끝납니다."""
        try:
            error_type = type(error).__name__
            self._failures.add(1, {"stage": "tick", "error_type": error_type})
            self._duration.record(elapsed_ms, {"outcome": "failure"})
            if self._failing != error_type:
                logger.warning("회의 중 연결 주기 실패: error_type=%s", error_type)
            self._failing = error_type
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "연결 주기 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )
