import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.live_dispatch.models import (
    DispatchTickReport,
    observable_error_type,
)

logger = logging.getLogger(__name__)


class LiveDispatchObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._ticks = self._meter.create_counter("heymoa.live_context.tick")
        self._notes = self._meter.create_counter("heymoa.live_context.note")
        self._failures = self._meter.create_counter("heymoa.live_context.tick_failure")

    def report(self, report: DispatchTickReport) -> None:
        try:
            self._report(report)
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "실시간 dispatch 지표를 남기지 못했습니다: error_type=%s",
                type(error).__name__,
            )

    def _report(self, report: DispatchTickReport) -> None:
        self._ticks.add(1, {"discovery_blocked": report.discovery_blocked})
        for note in report.notes:
            error_type = observable_error_type(note.error_type)
            logger.info(
                "실시간 dispatch 결과: note_id=%s run_key=%s from_sequence=%s "
                "to_sequence=%s gate=%s attempt_status=%s lane_status=%s "
                "lock_missed=%s error_type=%s",
                note.note_id,
                note.run_key or "none",
                note.from_sequence if note.from_sequence is not None else "none",
                note.to_sequence if note.to_sequence is not None else "none",
                note.gate or "none",
                note.attempt_status or "none",
                note.lane_status or "none",
                note.lock_missed,
                error_type or "none",
            )
            self._notes.add(
                1,
                {
                    "gate": str(note.gate or "none"),
                    "attempt_status": str(note.attempt_status or "none"),
                    "lane_status": str(note.lane_status or "none"),
                    "lock_missed": note.lock_missed,
                    "error_type": error_type or "none",
                },
            )

    def failure(self, error: BaseException) -> None:
        try:
            error_type = type(error).__name__
            logger.warning("실시간 dispatch tick에 실패했습니다: error_type=%s", error_type)
            self._failures.add(1, {"error_type": error_type})
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "실시간 dispatch 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )
