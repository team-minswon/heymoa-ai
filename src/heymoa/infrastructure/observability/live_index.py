import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.live_dispatch.indexing import IndexTickReport
from heymoa.application.services.relations.stage import RelationCounts

logger = logging.getLogger(__name__)


class LiveIndexObserver:
    """색인 작업의 결과를 지표로 남깁니다. 로그는 실패가 처음 나거나 종류가 바뀔 때만 냅니다.

    5 초 주기라 같은 실패를 매번 내면 진짜 신호가 묻힙니다. 개수는 지표가 셉니다.
    """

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
        self._relation_arrivals = self._meter.create_counter(
            "heymoa.live_context.index.relation_arrival"
        )
        self._failing: dict[str, str] = {}
        """단계·회의별로 마지막에 낸 실패 종류입니다. 이번 주기에 안 난 것은 지웁니다."""

    def report_tick(self, report: IndexTickReport) -> None:
        try:
            self._indexed.add(report.indexed_notes)
            self._embedded.add(report.embedded_rows)
            self._duration.record(report.elapsed_ms)
            self._observe_relations(report.relations)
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

    def _observe_relations(self, relations: RelationCounts) -> None:
        """끝난 회의에서 따라잡은 관계 도착입니다. cycle 의 `relation_arrival` 과 같은 결과로 가릅니다."""
        for count, outcome in (
            (relations.judged - relations.failed, "answered"),
            (relations.failed, "failed"),
            (relations.deferred, "deferred"),
        ):
            if count:
                self._relation_arrivals.add(count, {"outcome": outcome})

    def report_failure(self, error: BaseException) -> None:
        """관측이 실패해도 작업을 멈추지 않습니다. 이 호출이 올리면 워커 task 가 끝납니다."""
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
