import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.live_link.link_service import LinkTickReport, ThreadRunReport

__all__ = ["LiveLinkObserver"]

logger = logging.getLogger(__name__)


class LiveLinkObserver:
    """회의 중 연결 주기의 thread 별 실행·실패·소요 시간을 지표로 남깁니다. 실패 로그는 종류가 바뀔 때만 냅니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._runs = self._meter.create_counter("heymoa.live_link.runs")
        """thread 별 실행 결과입니다. `resumed` 는 밀린 실행을 이어 돌렸는지입니다."""
        self._lag = self._meter.create_histogram("heymoa.live_link.lag_batches")
        """실행 전 커서 뒤로 쌓인 처리 묶음 수입니다."""
        self._closed = self._meter.create_counter("heymoa.live_link.closed")
        self._failures = self._meter.create_counter("heymoa.live_link.failure")
        self._duration = self._meter.create_histogram("heymoa.live_link.duration", unit="ms")
        self._failing: str | None = None
        self._note_failing: set[str] = set()

    def report_tick(self, report: LinkTickReport) -> None:
        try:
            self._failing = None
            for run in report.runs:
                outcome = _outcome(run)
                self._runs.add(
                    1, {"thread": run.thread, "outcome": outcome, "resumed": run.resumed}
                )
                self._lag.record(run.lag_batches, {"thread": run.thread})
                failure = run.error_type or run.consumed
                if failure:
                    stage = f"{run.thread}.{run.failed_step}" if run.failed_step else run.thread
                    labels = {"stage": stage, "error_type": failure}
                    self._failures.add(1, {**labels, "consumed": run.error_type is None})
            self._closed.add(report.closed)
            for failure in report.failures:
                thread, _, error_type = failure.partition(":")
                self._failures.add(1, {"stage": thread, "error_type": error_type})
            failing = set(report.failures) | {
                f"{run.thread}:{run.error_type}" for run in report.runs if run.error_type
            }
            for failure in failing - self._note_failing:
                logger.warning("회의 중 연결 실패: %s", failure)
            if failing:
                self._note_failing |= failing
            elif any(run.error_type is None for run in report.runs):
                self._note_failing = set()
            if report.due:
                failed = report.failures or any(run.error_type for run in report.runs)
                outcome = "failure" if failed else "success"
                self._duration.record(report.elapsed_ms, {"outcome": outcome})
                logger.info(
                    "회의 중 연결: due=%s runs=%s closed=%s failed=%s",
                    report.due,
                    len(report.runs),
                    report.closed,
                    sum(1 for run in report.runs if run.error_type) + len(report.failures),
                )
        except Exception as error:  # noqa: BLE001
            logger.debug("연결 지표를 남기지 못했습니다: error_type=%s", type(error).__name__)

    def report_failure(self, error: BaseException, elapsed_ms: float) -> None:
        """연결 주기 전체의 실패를 남깁니다. 관측 오류는 삼킵니다."""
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


def _outcome(run: ThreadRunReport) -> str:
    """thread 실행 결과를 지표 값으로 바꿉니다.

    Returns:
        `failed`·`lost_claim`·`consumed`·`applied`·`skipped` 중 하나입니다.
    """
    if run.error_type:
        return "failed"
    if run.lost_claim:
        return "lost_claim"
    if run.consumed:
        return "consumed"
    return "applied" if run.applied else "skipped"
