import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.proposal_changes import FeedTickReport

logger = logging.getLogger(__name__)


class ProposalChangeObserver:
    """**주기가 밀리는지가 이 lane 의 지배 변수입니다.**

    피드가 뒤처지면 그 명제가 shortlist 에서 신선도 판정에 걸려 빠집니다. 밀린 양
    (`drained`)과 다 받았는지(`drain_completed`)를 같이 내야 그 원인을 가릅니다.
    """

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._ticks = self._meter.create_counter("heymoa.candidate_feed.tick")
        self._notes = self._meter.create_counter("heymoa.candidate_feed.note")
        self._changes = self._meter.create_counter("heymoa.candidate_feed.operation")
        self._embeddings = self._meter.create_counter("heymoa.candidate_feed.embedding")
        self._abandoned = self._meter.create_counter("heymoa.candidate_feed.embedding_abandoned")
        """결정적 거절로 포기한 행입니다. 상시로 뜨면 입력이 계약을 넘고 있습니다."""
        self._duration = self._meter.create_histogram(
            "heymoa.candidate_feed.tick.duration", unit="ms"
        )
        """주기 소요입니다. 로그는 활동이 있을 때만 나므로 분포는 이쪽이 들고 있습니다."""
        self._failures = self._meter.create_counter("heymoa.candidate_feed.tick_failure")
        self._repeated: tuple[str, int] = ("", 0)

    def report_tick(self, report: FeedTickReport) -> None:
        try:
            self._report(report)
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "명제 변경 피드 지표를 남기지 못했습니다: error_type=%s", type(error).__name__
            )

    def _report(self, report: FeedTickReport) -> None:
        self._recovered()
        self._ticks.add(1, {"discovery_error_type": report.discovery_error_type or "none"})
        self._duration.record(report.elapsed_ms)
        self._cycle(report)
        for note in report.notes:
            error_type = note.error_type or "none"
            # **빈 tick 은 안 냅니다.** 5초마다 활성 회의마다 도는 자리라, 소비도 실패도
            # 없는 줄이 하루 수만 개 쌓이면 진짜 신호가 그 안에 묻힙니다. 개수는 아래
            # 지표가 그대로 들고 있으므로 접어도 잃는 것이 없습니다.
            if note.drained or note.embedded or note.abandoned or note.error_type:
                logger.info(
                    "명제 변경 피드 소비 결과: note_id=%s drained=%d embedded=%d abandoned=%d "
                    "drain_completed=%s backfilled=%s error_type=%s",
                    note.note_id,
                    note.drained,
                    note.embedded,
                    note.abandoned,
                    note.drain_completed,
                    note.backfilled,
                    error_type,
                )
            self._notes.add(
                1,
                {
                    "drain_completed": note.drain_completed,
                    "backfilled": note.backfilled,
                    "error_type": error_type,
                    "lock_missed": note.lock_missed,
                },
            )
            if note.drained:
                self._changes.add(note.drained, {"backfilled": note.backfilled})
            if note.embedded:
                self._embeddings.add(note.embedded)
            if note.abandoned:
                self._abandoned.add(note.abandoned)

    def _cycle(self, report: FeedTickReport) -> None:
        """주기 한 줄입니다 — 성공·실패·소요. **활동이 없으면 접습니다.**

        5초마다 도는 자리라 빈 줄이 하루 17,000 개입니다. 분포는 위 histogram 이
        들고 있으므로 접어도 잃는 것이 없습니다.
        """
        drained = sum(note.drained for note in report.notes)
        failed = sum(1 for note in report.notes if note.error_type)
        if not (drained or failed or report.discovery_error_type):
            return
        logger.info(
            "명제 변경 피드 주기: notes=%d drained=%d failed=%d elapsed_ms=%d discovery_error_type=%s",
            len(report.notes),
            drained,
            failed,
            report.elapsed_ms,
            report.discovery_error_type or "none",
        )

    def report_failure(self, error: BaseException) -> None:
        """지표는 매번, 로그는 처음과 회복 때만입니다. 주기로 도는 루프입니다."""
        try:
            error_type = type(error).__name__
            self._failures.add(1, {"error_type": error_type})
            previous, count = self._repeated
            if previous == error_type:
                self._repeated = (error_type, count + 1)
                return
            self._repeated = (error_type, 1)
            logger.warning("명제 변경 피드 주기에 실패했습니다: error_type=%s", error_type)
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "명제 변경 피드 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )

    def _recovered(self) -> None:
        error_type, count = self._repeated
        if not error_type:
            return
        self._repeated = ("", 0)
        logger.warning(
            "명제 변경 피드 주기가 회복했습니다: error_type=%s repeated=%d", error_type, count
        )
