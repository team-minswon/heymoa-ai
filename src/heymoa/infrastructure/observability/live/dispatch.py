import logging
from dataclasses import replace

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTickReport,
    ShortlistReport,
    observable_error_type,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

logger = logging.getLogger(__name__)

BLOCKING_LANE = frozenset(
    {LaneStatus.BLOCKED_AUTH, LaneStatus.BLOCKED_CONTRACT, LaneStatus.STOPPED_NOT_FOUND}
)


class LiveDispatchObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._ticks = self._meter.create_counter("heymoa.live_context.tick")
        self._notes = self._meter.create_counter("heymoa.live_context.note")
        self._failures = self._meter.create_counter("heymoa.live_context.tick_failure")
        self._stage_duration = self._meter.create_histogram(
            "heymoa.live_context.stage.duration", unit="ms"
        )
        self._judge_truncated = self._meter.create_counter("heymoa.live_context.judge_truncated")
        """물음 상한에 잘려 판정 없이 통과한 새 명제 수입니다."""
        self._unindexed = self._meter.create_counter("heymoa.live_context.shortlist_unindexed")
        """색인이 아직 모르는 후보 수입니다. 식별자 축으로만 순위에 선 후보입니다."""
        self._repeated: tuple[str, int] = ("", 0)
        self._blocked: dict[str, LaneStatus] = {}
        """note 별로 마지막에 올린 차단 상태입니다. 같은 차단은 처음 한 번만 올립니다."""

    def report_tick(self, report: DispatchTickReport) -> None:
        try:
            self._report(report)
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "실시간 dispatch 지표를 남기지 못했습니다: error_type=%s",
                type(error).__name__,
            )

    def _report(self, report: DispatchTickReport) -> None:
        self._recovered()
        self._ticks.add(
            1,
            {
                "discovery_blocked": report.discovery_blocked,
                "discovery_error_type": _observed(report.discovery_error_type) or "none",
            },
        )
        for note in report.notes:
            error_type = _observed(note.error_type)
            if _idle(note):
                self._notes.add(1, _note_attributes(note, error_type))
                continue
            logger.log(
                self._level(note),
                "실시간 dispatch 결과: note_id=%s run_key=%s from_sequence=%s "
                "to_sequence=%s gate=%s attempt_status=%s lane_status=%s note_deleted=%s "
                "lock_missed=%s delivery=%s error_type=%s unit_record_error_type=%s "
                "cycle_record_error_type=%s endpoint_record_error_type=%s index_error_type=%s "
                "judge_error_type=%s "
                "screened_answers=%s screened_judge=%s judge_truncated=%s batch_wait_ms=%s "
                "segments_fetch_ms=%s snapshot_ms=%s model_ms=%s judge_ms=%s "
                "payload_prepare_ms=%s apply_ms=%s unit_record_ms=%s index_ms=%s recovery_ms=%s "
                "total_ms=%s shortlist_size=%s shortlist_unindexed=%s "
                "shortlist_channels=%s",
                note.note_id,
                note.run_key or "none",
                note.from_sequence if note.from_sequence is not None else "none",
                note.to_sequence if note.to_sequence is not None else "none",
                note.gate or "none",
                note.attempt_status or "none",
                note.lane_status or "none",
                note.note_deleted,
                note.lock_missed,
                note.delivery or "none",
                error_type or "none",
                _observed(note.unit_record_error_type) or "none",
                _observed(note.cycle_record_error_type) or "none",
                _observed(note.endpoint_record_error_type) or "none",
                _observed(note.index_error_type) or "none",
                _observed(note.judge_error_type) or "none",
                note.screened_answers,
                note.screened_judge,
                note.judge_truncated,
                _shown(note.timings.batch_wait_ms),
                _shown(note.timings.segments_fetch_ms),
                _shown(note.timings.snapshot_ms),
                _shown(note.timings.model_ms),
                _shown(note.timings.judge_ms),
                _shown(note.timings.payload_prepare_ms),
                _shown(note.timings.apply_ms),
                _shown(note.timings.unit_record_ms),
                _shown(note.timings.index_ms),
                _shown(note.timings.recovery_ms),
                _shown(note.timings.total_ms),
                _shown(None if note.shortlist is None else note.shortlist.size),
                _shown(None if note.shortlist is None else note.shortlist.unindexed),
                _channels(note.shortlist),
            )
            if note.closed_unprocessable:
                logger.error(
                    "실시간 분석 구간 처리 불가로 닫음: note_id=%s from_sequence=%s "
                    "to_sequence=%s failure=%s deliveries=%s",
                    note.note_id,
                    note.from_sequence,
                    note.to_sequence,
                    error_type or "other",
                    _shown(note.delivery_count),
                )
            self._observe_shortlist(note.shortlist)
            self._observe_screening(note)
            self._notes.add(1, _note_attributes(note, error_type))
            for stage, value in note.timings.observed():
                self._stage_duration.record(
                    value,
                    {
                        "stage": stage,
                        "attempt_status": str(note.attempt_status or "none"),
                    },
                )

    def _observe_screening(self, note: DispatchNoteReport) -> None:
        """판정 없이 통과한 새 명제를 셉니다. 거른 수는 결과 로그 한 줄에 있습니다."""
        if note.judge_truncated:
            self._judge_truncated.add(note.judge_truncated)

    def _level(self, note: DispatchNoteReport) -> int:
        """tick 결과의 로그 레벨을 고릅니다.

        실패와 lane 차단은 올리고, lock 경합만 있던 idle tick 은 `DEBUG` 로 내립니다.
        """
        lane = note.lane_status
        if lane in BLOCKING_LANE:
            note_id = str(note.note_id)
            if self._blocked.get(note_id) == lane:
                return logging.DEBUG
            self._blocked[note_id] = lane
            if lane is LaneStatus.STOPPED_NOT_FOUND:
                return logging.INFO if note.note_deleted else logging.WARNING
            return logging.ERROR
        if lane is LaneStatus.ACTIVE:
            self._blocked.pop(str(note.note_id), None)
        if note.attempt_status is AttemptStatus.FAILED:
            return logging.WARNING
        if _lock_only(note):
            return logging.DEBUG
        return logging.INFO

    def _observe_shortlist(self, shortlist: ShortlistReport | None) -> None:
        """색인이 모르는 후보 수를 셉니다. 축별 개수는 결과 로그 한 줄에 있습니다."""
        if shortlist is None:
            return
        self._unindexed.add(shortlist.unindexed)

    def report_failure(self, error: BaseException) -> None:
        """tick 실패를 남깁니다. 지표는 매번, 로그는 처음과 종류가 바뀔 때만 냅니다."""
        try:
            error_type = type(error).__name__
            self._failures.add(1, {"error_type": error_type})
            previous, count = self._repeated
            if previous == error_type:
                self._repeated = (error_type, count + 1)
                return
            self._repeated = (error_type, 1)
            logger.warning("실시간 dispatch tick에 실패했습니다: error_type=%s", error_type)
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "실시간 dispatch 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )

    def _recovered(self) -> None:
        """회복했을 때 이어진 실패 횟수를 로그 한 줄로 남깁니다."""
        error_type, count = self._repeated
        if not error_type:
            return
        self._repeated = ("", 0)
        logger.warning(
            "실시간 dispatch tick이 회복했습니다: error_type=%s repeated=%d", error_type, count
        )


def _lock_only(note: DispatchNoteReport) -> bool:
    """lock 경합 말고는 아무것도 없던 tick 인지 봅니다."""
    return note.lock_missed and _idle(replace(note, lock_missed=False))


def _idle(note: DispatchNoteReport) -> bool:
    """run·상태 전이·실패·lock 경합이 모두 없던 tick 인지 봅니다."""
    return (
        note.run_key is None
        and note.gate is None
        and note.attempt_status is None
        and note.lane_status is None
        and not note.lock_missed
        and note.error_type is None
        and note.unit_record_error_type is None
        and note.cycle_record_error_type is None
        and note.endpoint_record_error_type is None
        and note.index_error_type is None
        and note.judge_error_type is None
        and note.screened_answers == 0
        and note.screened_judge == 0
        and note.judge_truncated == 0
        and note.shortlist is None
    )


def _note_attributes(note: DispatchNoteReport, error_type: str | None) -> dict[str, str | bool]:
    return {
        "gate": str(note.gate or "none"),
        "attempt_status": str(note.attempt_status or "none"),
        "lane_status": str(note.lane_status or "none"),
        "lock_missed": note.lock_missed,
        "delivery": str(note.delivery or "none"),
        "error_type": error_type or "none",
        "unit_record_error_type": _observed(note.unit_record_error_type) or "none",
        "cycle_record_error_type": _observed(note.cycle_record_error_type) or "none",
        "endpoint_record_error_type": _observed(note.endpoint_record_error_type) or "none",
        "index_error_type": _observed(note.index_error_type) or "none",
        "judge_error_type": _observed(note.judge_error_type) or "none",
    }


def _observed(value: str | None) -> str | None:
    """note 의 실패 종류를 지표 라벨로 고릅니다. 실패했는데 모르는 종류면 `other` 입니다."""
    if value is None:
        return None
    return observable_error_type(value) or "other"


def _channels(shortlist: ShortlistReport | None) -> str:
    if shortlist is None or not shortlist.channels:
        return "none"
    return ",".join(f"{channel}:{count}" for channel, count in shortlist.channels)


def _shown(value: int | None) -> int | str:
    return "none" if value is None else value
