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
from heymoa.application.services.relations.stage import RelationCounts
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

logger = logging.getLogger(__name__)

# 자동으로 안 풀리는 상태입니다. `BLOCKED_AUTH` 는 재기동으로 되살아나고 `BLOCKED_CONTRACT` 는
# 사람이 원장을 고쳐야 풉니다 — 그래서 `ERROR` 입니다. `STOPPED_NOT_FOUND` 는 노트가 지워진
# 것이라 사람이 할 일이 없습니다. 표식이 있으면 `INFO`, 삭제 메시지가 아직이면 `WARNING` 입니다.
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
        self._shortlist = self._meter.create_counter("heymoa.live_context.shortlist")
        self._screened = self._meter.create_counter("heymoa.live_context.screened")
        self._judge_truncated = self._meter.create_counter("heymoa.live_context.judge_truncated")
        """물음 상한에 잘려 판정 없이 통과한 새 명제 수입니다. cycle 의 1할을 넘으면 상한을 다시 잡습니다
        (`docs/decisions/2026-09-28-live-stream-consumption.md`)."""
        self._relation_arrivals = self._meter.create_counter("heymoa.live_context.relation_arrival")
        self._relation_questions = self._meter.create_counter(
            "heymoa.live_context.relation_question"
        )
        """잘린 물음이 물은 물음의 1할을 넘으면 질문 수 상한을 다시 봅니다(ADR 2026-09-28)."""
        self._unindexed = self._meter.create_counter("heymoa.live_context.shortlist_unindexed")
        """색인이 아직 모르는 후보 수입니다. 검색 축 없이 식별자 축으로만 순위에 선 것입니다.

        **상시로 뜨면 피드 주기를 줄여야 합니다.** 검색 축이 비면 지금 발화와 닮아서 뽑히는
        길이 막혀 그 후보를 겨냥한 정정이 CREATE 중복으로 새로 서므로, 이 값이 곧
        near-duplicate 의 선행 지표입니다."""
        self._repeated: tuple[str, int] = ("", 0)
        self._blocked: dict[str, LaneStatus] = {}
        """note 별로 마지막에 올린 차단 상태입니다.

        막힌 note 는 discovery 에 계속 걸려 **1초마다 같은 줄**이 옵니다. 그대로 `ERROR` 를
        내면 한 회의가 하루 86,400줄을 쌓아 진짜 신호를 묻습니다. 처음 한 번만 올리고
        그 뒤는 `DEBUG` 로 내립니다 — tick 실패에 이미 쓰는 접기와 같은 방식입니다."""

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
                # 재시도로 넘긴 discovery 실패입니다. 없으면 server 장애가 정상 tick 이 됩니다.
                "discovery_error_type": _observed(report.discovery_error_type) or "none",
            },
        )
        for note in report.notes:
            error_type = _observed(note.error_type)
            # 아무 일도 없던 note 는 로그를 안 남깁니다. 1초 루프라 회의마다 하루 86,400줄이
            # 쌓여 진짜 신호가 묻힙니다. 지표는 아래에서 그대로 셉니다.
            if _idle(note):
                self._notes.add(1, _note_attributes(note, error_type))
                continue
            logger.log(
                self._level(note),
                "실시간 dispatch 결과: note_id=%s run_key=%s from_sequence=%s "
                "to_sequence=%s gate=%s attempt_status=%s lane_status=%s note_deleted=%s "
                "lock_missed=%s delivery=%s error_type=%s unit_record_error_type=%s "
                "cycle_record_error_type=%s index_error_type=%s relation_error_type=%s "
                "relation_judged=%s relation_failed=%s relation_deferred=%s "
                "relation_questions=%s relation_truncated=%s judge_error_type=%s "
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
                _observed(note.index_error_type) or "none",
                _observed(note.relation_error_type) or "none",
                *_relation_fields(note.relations),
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
            self._observe_shortlist(note.shortlist)
            self._observe_screening(note)
            self._observe_relations(note.relations)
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
        """거른 새 명제를 사유별로 셉니다. 과잉 생성을 얼마나 막는지가 여기서 보입니다."""
        if note.screened_answers:
            self._screened.add(note.screened_answers, {"reason": "answer"})
        if note.screened_judge:
            self._screened.add(note.screened_judge, {"reason": "judge"})
        if note.judge_truncated:
            self._judge_truncated.add(note.judge_truncated)

    def _observe_relations(self, relations: RelationCounts | None) -> None:
        """도착은 답함·실패·넘김으로, 물음은 물음·잘림으로 셉니다. 실패는 관계 없음으로 닫힌 것입니다."""
        if relations is None:
            return
        for count, outcome in (
            (relations.judged - relations.failed, "answered"),
            (relations.failed, "failed"),
            (relations.deferred, "deferred"),
        ):
            if count:
                self._relation_arrivals.add(count, {"outcome": outcome})
        for count, outcome in (
            (relations.questions, "asked"),
            (relations.truncated_questions, "truncated"),
        ):
            if count:
                self._relation_questions.add(count, {"outcome": outcome})

    def _level(self, note: DispatchNoteReport) -> int:
        """**레벨이 곧 소음 예산입니다.** 1초 루프라 전부 올리면 아무것도 안 올린 것과 같습니다.

        올리는 것은 둘뿐입니다.

        - **실패**(`FAILED`) — 대기 칸으로 가 backoff 뒤 다시 듭니다. 잃지는 않지만 그 구간의
          분석이 늦고, 같은 구간이 도는 것은 결정적 실패입니다. 옛 `ABANDONED` 는 결과물에
          구멍을 뚫었는데 아무도 못 봤습니다 (APP-645).
        - **lane 차단** — 자동 회복이 없습니다. 그 회의의 실시간 정리가 거기서 끝납니다.

        내리는 것은 하나입니다.

        - **락 경합만 있고 나머지는 idle 인 tick** — 태스크가 둘이라 매초 한쪽은 집니다.
          24시간에 10,501줄, **전체 로그의 41%** 가 「옆이 일하는 중이라 나는 아무것도 안 했다」
          였습니다. 줄을 없애지 않고 `DEBUG` 로 내려 `LOG_LEVEL=DEBUG` 로 되살릴 수 있게 둡니다.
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
        """**축별로 셉니다.** 총 개수만 보면 한 축이 죽은 것이 안 드러납니다."""
        if shortlist is None:
            return
        self._unindexed.add(shortlist.unindexed)
        for channel, count in shortlist.channels:
            self._shortlist.add(count, {"channel": channel})

    def report_failure(self, error: BaseException) -> None:
        """**지표는 매번, 로그는 처음과 회복 때만.**

        1초마다 도는 루프라 server 가 내려가 있으면 같은 줄이 하루 86,400개 쌓입니다.
        그러면 진짜 신호가 그 안에 묻힙니다. 지표는 그대로 매번 올려서 개수를 잃지 않습니다.
        """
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
        """실패가 몇 번 이어졌는지는 회복할 때 한 줄로 갚습니다."""
        error_type, count = self._repeated
        if not error_type:
            return
        self._repeated = ("", 0)
        logger.warning(
            "실시간 dispatch tick이 회복했습니다: error_type=%s repeated=%d", error_type, count
        )


def _lock_only(note: DispatchNoteReport) -> bool:
    """lock 경합 말고는 아무것도 없던 tick 입니다.

    **`_idle` 을 그대로 재사용합니다.** 조건을 따로 적으면 둘이 갈라져, 나중에 `_idle` 에
    칸이 하나 늘 때 여기만 남아 **진짜 신호가 조용히 `DEBUG` 로 떨어집니다.**
    """
    return note.lock_missed and _idle(replace(note, lock_missed=False))


def _idle(note: DispatchNoteReport) -> bool:
    """run 도, 상태 전이도, 실패도, lock 경합도 없던 tick 입니다."""
    return (
        note.run_key is None
        and note.gate is None
        and note.attempt_status is None
        and note.lane_status is None
        and not note.lock_missed
        and note.error_type is None
        and note.unit_record_error_type is None
        and note.cycle_record_error_type is None
        and note.index_error_type is None
        and note.relation_error_type is None
        and note.relations is None
        and note.judge_error_type is None
        and note.screened_answers == 0
        and note.screened_judge == 0
        and note.judge_truncated == 0
        and note.shortlist is None
    )


def _relation_fields(relations: RelationCounts | None) -> tuple[int | str, ...]:
    if relations is None:
        return ("none",) * 5
    return (
        relations.judged,
        relations.failed,
        relations.deferred,
        relations.questions,
        relations.truncated_questions,
    )


def _note_attributes(note: DispatchNoteReport, error_type: str | None) -> dict[str, str | bool]:
    return {
        "gate": str(note.gate or "none"),
        "attempt_status": str(note.attempt_status or "none"),
        "lane_status": str(note.lane_status or "none"),
        "lock_missed": note.lock_missed,
        # 재처리 단계의 FAILED 가 쌓이면 결정적 실패가 고리를 도는 것입니다. 경보가 이것을 봅니다.
        "delivery": str(note.delivery or "none"),
        "error_type": error_type or "none",
        # **기록 실패는 attempt 실패와 갈라 셉니다.** 색인이 못 쓴 것을
        # 분류 실패로 합치면 둘 중 어느 쪽이 도는지 대시보드가 못 가릅니다.
        "unit_record_error_type": _observed(note.unit_record_error_type) or "none",
        "cycle_record_error_type": _observed(note.cycle_record_error_type) or "none",
        "index_error_type": _observed(note.index_error_type) or "none",
        "relation_error_type": _observed(note.relation_error_type) or "none",
        "judge_error_type": _observed(note.judge_error_type) or "none",
    }


def _observed(value: str | None) -> str | None:
    """실패했으면 반드시 무엇이든 남깁니다. 모르는 예외 종류는 `other` 입니다.

    **`none` 으로 내리면 실패한 note 가 성공한 note 와 지표에서 똑같아 보입니다.**
    컨테이너로 띄워 보니 `AuthenticationError` 로 매 cycle 죽는 note 가 그렇게 찍히고
    있었습니다 — 로그 한 줄에만 진실이 있고 지표는 조용했습니다.

    목록을 여는 대신 한 칸으로 모읍니다. cardinality 는 묶이고 실패는 안 숨습니다.
    """
    if value is None:
        return None
    return observable_error_type(value) or "other"


def _channels(shortlist: ShortlistReport | None) -> str:
    if shortlist is None or not shortlist.channels:
        return "none"
    return ",".join(f"{channel}:{count}" for channel, count in shortlist.channels)


def _shown(value: int | None) -> int | str:
    return "none" if value is None else value
