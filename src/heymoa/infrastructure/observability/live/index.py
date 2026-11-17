import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.live_dispatch.live_index_service import IndexTickReport

logger = logging.getLogger(__name__)


class LiveIndexObserver:
    """실시간 색인 작업의 결과를 지표로 남깁니다. 로그는 실패가 처음 나거나 종류가 바뀔 때만 냅니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._indexed = self._meter.create_counter("heymoa.live_context.index.notes")
        self._embedded = self._meter.create_counter("heymoa.live_context.index.embeddings")
        self._failures = self._meter.create_counter("heymoa.live_context.index.failure")
        self._duration = self._meter.create_histogram(
            "heymoa.live_context.index.duration", unit="ms"
        )
        self._embedding_duration = self._meter.create_histogram(
            "heymoa.live_context.index.embedding.duration", unit="ms"
        )
        self._failing: dict[str, str] = {}
        """단계·회의별로 마지막에 남긴 실패 종류입니다."""

    def report_tick(self, report: IndexTickReport) -> None:
        try:
            self._indexed.add(report.indexed_notes)
            self._embedded.add(report.embedded_rows)
            self._duration.record(report.elapsed_ms)
            for note_id in report.deleted_notes:
                logger.info(
                    "지운 노트라 색인 대기열에서 빼고 다시 정리했습니다",
                    extra={"note_id": str(note_id)},
                )
            current: dict[str, str] = {}
            for call in report.embeddings:
                outcome = "success" if call.error_type is None else "failure"
                self._embedding_duration.record(
                    call.elapsed_ms,
                    {"outcome": outcome, "error_type": call.error_type or "none"},
                )
                if call.error_type is not None:
                    self._note_failure(current, "embed", call.error_type, str(call.note_id))
            for failure in report.failures:
                self._note_failure(
                    current, failure.stage, failure.error_type, str(failure.note_id or "")
                )
            self._failing = current
        except Exception as error:  # noqa: BLE001
            logger.debug("색인 작업 지표를 남기지 못했습니다: error_type=%s", type(error).__name__)

    def report_failure(self, error: BaseException) -> None:
        """색인 주기 전체의 실패를 남깁니다. 관측 오류는 삼킵니다."""
        try:
            current: dict[str, str] = {}
            self._note_failure(current, "tick", type(error).__name__, "")
            self._failing = current
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "색인 주기 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )

    def _note_failure(
        self, current: dict[str, str], stage: str, error_type: str, note_id: str
    ) -> None:
        self._failures.add(1, {"stage": stage, "error_type": error_type})
        key = f"{stage}:{note_id or '-'}"
        current[key] = error_type
        if self._failing.get(key) != error_type:
            logger.warning(
                "실시간 색인 작업이 실패했습니다: stage=%s error_type=%s",
                stage,
                error_type,
                extra={"note_id": note_id},
            )
