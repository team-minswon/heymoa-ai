import logging
from collections import Counter

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.relations import RelationCountsDto
from heymoa.application.services.relations.live_relation_service import (
    RelationRunReport,
    RelationTickReport,
)

__all__ = ["LiveRelationObserver"]

_NEEDS_OPERATOR = frozenset({"RelationLedgerAuthError"})
"""사람이 설정을 고쳐야 풀리는 실패 유형입니다. `ERROR` 로 남깁니다."""

_LEDGER_REJECTIONS = frozenset({"UNKNOWN_REVISION", "SAME_PROPOSAL", "UNSTATED"})
"""지표에 그대로 남기는 원장 거절 사유입니다. 앞 둘이 서버 계약의 사유 전부이고(APP-921), 그 밖은 `OTHER` 로
묶어 계열 수를 묶어 둡니다."""

logger = logging.getLogger(__name__)


class LiveRelationObserver:
    """관계 흐름의 지연·건너뜀·실패 사유·판정 수를 지표로 남깁니다.

    로그는 실패가 처음 나거나 종류가 바뀔 때만 냅니다. `relation_poll_seconds` 주기로 돌아 같은 실패를 매번 내면
    진짜 신호가 묻힙니다.
    """

    def __init__(self, meter: Meter | None = None) -> None:
        self._meter = meter or metrics.get_meter(__name__)
        self._duration = self._meter.create_histogram(
            "heymoa.live_context.relation_flow.duration", unit="ms"
        )
        self._skipped = self._meter.create_counter("heymoa.live_context.relation_flow.skipped")
        """사유(`reason`)별로 띄우지 않은 흐름 수입니다. `leased` 는 다른 태스크가 같은 회의를 도는 것입니다."""
        self._coalesced = self._meter.create_counter("heymoa.live_context.relation_flow.coalesced")
        """도는 동안 와서 합쳐 둔 신호 수입니다. 늘 높으면 판정이 적용 주기보다 느린 것입니다."""
        self._failures = self._meter.create_counter("heymoa.live_context.relation_flow.failure")
        self._ended_unjudged = self._meter.create_histogram(
            "heymoa.live_context.relation_ended_unjudged"
        )
        """폴링이 집은 끝난 회의마다 판정 안 받은 열린 명제 수입니다. 줄지 않으면 남은 도착분이 막힌 것입니다."""
        self._arrivals = self._meter.create_counter("heymoa.live_context.relation_arrival")
        self._judge_failures = self._meter.create_counter(
            "heymoa.live_context.relation_judge_failure"
        )
        """관계 없음으로 닫은 도착의 사유입니다. 재시도가 없어 이것이 잃은 판정의 전부입니다."""
        self._questions = self._meter.create_counter("heymoa.live_context.relation_question")
        """잘린 물음이 물은 물음의 1할을 넘으면 질문 수 상한을 다시 봅니다(ADR 2026-09-28)."""
        self._ledger_rejections = self._meter.create_counter(
            "heymoa.live_context.relation_ledger_rejection"
        )
        """서버 원장이 사유(`reason`)별로 거절한 사건 수입니다."""
        self._dropped_history = self._meter.create_counter(
            "heymoa.live_context.relation_history_dropped"
        )
        """원장에서 읽은 이력 중 생애주기 규칙을 어겨 접지 않은 사건 수입니다. 0 이 아니면 서버 이력을 봅니다."""
        self._failing: dict[str, str] = {}
        """단계·회의별로 마지막에 낸 실패 종류입니다. 이번 주기에 안 난 것은 지웁니다."""
        self._current: dict[str, str] = {}

    def report_tick(self, report: RelationTickReport) -> None:
        self._current = {}
        try:
            for reason, count in report.skipped.items():
                self._skipped.add(count, {"reason": str(reason)})
            if report.coalesced:
                self._coalesced.add(report.coalesced)
            for count in report.ended_unjudged:
                self._ended_unjudged.record(count, {})
            if report.find_error_type is not None:
                self._fail("find", report.find_error_type, "")
            for run in report.runs:
                self._observe_run(run)
            self._failing = self._current
        except Exception as error:  # noqa: BLE001
            logger.debug("관계 흐름 지표를 남기지 못했습니다: error_type=%s", type(error).__name__)

    def report_failure(self, error: BaseException) -> None:
        """관측이 실패해도 작업을 멈추지 않습니다. 이 호출이 올리면 워커 task 가 끝납니다."""
        self._current = {}
        try:
            self._fail("tick", type(error).__name__, "")
            self._failing = self._current
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "관계 흐름 실패 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )

    def _observe_run(self, run: RelationRunReport) -> None:
        outcome = "success" if run.error_type is None else "failure"
        self._duration.record(run.elapsed_ms, {"trigger": str(run.trigger), "outcome": outcome})
        if run.error_type is not None:
            self._fail("run", run.error_type, str(run.note_id))
        if run.counts is not None:
            self._observe_counts(run.counts)

    def _observe_counts(self, counts: RelationCountsDto) -> None:
        for count, outcome in (
            (counts.judged - counts.failed, "answered"),
            (counts.failed, "failed"),
            (counts.deferred, "deferred"),
        ):
            if count:
                self._arrivals.add(count, {"outcome": outcome})
        for error_type in counts.failure_types:
            self._judge_failures.add(1, {"error_type": error_type})
        for count, outcome in (
            (counts.questions, "asked"),
            (counts.truncated_questions, "truncated"),
        ):
            if count:
                self._questions.add(count, {"outcome": outcome})
        if counts.dropped_history:
            self._dropped_history.add(counts.dropped_history)
        reasons = (r if r in _LEDGER_REJECTIONS else "OTHER" for r in counts.ledger_rejections)
        for reason, count in Counter(reasons).items():
            self._ledger_rejections.add(count, {"reason": reason})

    def _fail(self, stage: str, error_type: str, note_id: str) -> None:
        self._failures.add(1, {"stage": stage, "error_type": error_type})
        key = f"{stage}:{note_id or '-'}"
        self._current[key] = error_type
        if self._failing.get(key) == error_type:
            return
        # 원장 인증 실패는 사람이 내부 토큰을 고쳐야 풀립니다. 분류 lane 의 BLOCKED_AUTH 와 같은 뜻입니다.
        level = logging.ERROR if error_type in _NEEDS_OPERATOR else logging.WARNING
        logger.log(
            level,
            "실시간 관계 흐름이 실패했습니다: stage=%s error_type=%s",
            stage,
            error_type,
            extra={"note_id": note_id},
        )
