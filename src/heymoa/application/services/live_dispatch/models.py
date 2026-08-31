from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedApply, PreparedAttempt
from heymoa.application.dto.live_transitions import (
    DurableTransition,
    LaneBlockTransition,
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

_OBSERVABLE_ERROR_TYPES = frozenset(
    {
        # server 의 apply 거절 코드입니다. 목록에 없으면 원장에는 남는데 지표는 none 을 냅니다.
        "CONTEXT_APPLY_INVALID",
        "CYCLE_TIMEOUT",
        "IndexError",
        "KeyError",
        "LiveAuthError",
        "LiveContractError",
        "LiveRecoveryTransientError",
        "LiveRetryableError",
        "LiveSnapshotRequeryError",
        "LiveSnapshotStoppedError",
        "LiveUnknownApplyResultError",
        # 우리가 만든 사유입니다. 목록에 없으면 원장에는 남는데 지표는 none 을 냅니다.
        "REPUBLISH_EXHAUSTED",
        "RuntimeError",
        "TimeoutError",
        "TypeError",
        "ValueError",
    }
)


def observable_error_type(value: str | None) -> str | None:
    """**server 가 준 실패 문구를 세정합니다.** 목록에 없으면 안 싣습니다 — 전사 본문이
    그대로 올 수 있는 자리라 한 칸으로 모으는 것도 안전하지 않습니다."""
    return value if value in _OBSERVABLE_ERROR_TYPES else None


@dataclass(frozen=True, slots=True)
class ShortlistReport:
    """이번 cycle 의 선별이 무엇으로 몇 칸을 채웠나입니다.

    **축별로 셉니다.** 한 축이 죽어도 RRF 가 나머지로 답해서 총 개수만으로는 안 드러납니다 —
    임베딩이 안 채워진 회의는 의미 축이 0 인 채로 조용히 두 축으로 돕니다.
    """

    size: int
    stale_excluded: int
    channels: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class DispatchNoteReport:
    note_id: Tsid
    run_key: Tsid | None = None
    from_sequence: int | None = None
    to_sequence: int | None = None
    gate: BatchGate | None = None
    attempt_status: AttemptStatus | None = None
    lane_status: LaneStatus | None = None
    lock_missed: bool = False
    error_type: str | None = None
    unit_record_error_type: str | None = None
    shortlist: "ShortlistReport | None" = None
    timings: "DispatchTimings" = field(default_factory=lambda: DispatchTimings())


@dataclass(frozen=True, slots=True)
class DispatchTickReport:
    notes: tuple[DispatchNoteReport, ...] = ()
    discovery_blocked: bool = False
    discovery_error_type: str | None = None
    """discovery 가 실패했는데 tick 은 계속 돈 자리입니다.

    **없으면 server 장애가 정상 tick 으로 집계됩니다.** 재시도 가능한 실패는 빈 목록으로
    바뀌어 `discovery_blocked` 를 안 세우므로, 지표에 남는 것이 여기 하나뿐입니다.
    """


@dataclass(slots=True)
class DispatchTimings:
    batch_wait_ms: int | None = None
    segments_fetch_ms: int | None = None
    snapshot_ms: int | None = None
    model_ms: int | None = None
    payload_prepare_ms: int | None = None
    prepared_persist_ms: int | None = None
    apply_ms: int | None = None
    unit_record_ms: int | None = None
    recovery_ms: int | None = None
    total_ms: int | None = None

    @contextmanager
    def measure(self, field_name: str, monotonic: Callable[[], float]) -> Generator[None]:
        started = monotonic()
        try:
            yield
        finally:
            elapsed = max(0, round((monotonic() - started) * 1000))
            current = getattr(self, field_name)
            setattr(self, field_name, elapsed + (current or 0))

    def observed(self) -> tuple[tuple[str, int], ...]:
        values = (
            ("batch_wait", self.batch_wait_ms),
            ("segments_fetch", self.segments_fetch_ms),
            ("snapshot", self.snapshot_ms),
            ("model", self.model_ms),
            ("payload_prepare", self.payload_prepare_ms),
            ("prepared_persist", self.prepared_persist_ms),
            ("apply", self.apply_ms),
            ("unit_record", self.unit_record_ms),
            ("recovery", self.recovery_ms),
            ("total", self.total_ms),
        )
        return tuple((name, value) for name, value in values if value is not None)


@dataclass(frozen=True, slots=True)
class DispatchExecutionReport:
    attempt_status: AttemptStatus | None = None
    lane_status: LaneStatus | None = None
    error_type: str | None = None
    unit_record_error_type: str | None = None
    shortlist: ShortlistReport | None = None


def execution_report(
    transition: DurableTransition | None,
    completed_status: AttemptStatus | None,
    failure: str | None = None,
    unit_record_failure: str | None = None,
    shortlist: ShortlistReport | None = None,
) -> DispatchExecutionReport:
    report = _outcome_report(transition, completed_status, failure)
    return replace(
        report,
        unit_record_error_type=unit_record_failure or report.unit_record_error_type,
        shortlist=shortlist or report.shortlist,
    )


def _outcome_report(
    transition: DurableTransition | None,
    completed_status: AttemptStatus | None,
    failure: str | None,
) -> DispatchExecutionReport:
    report = _transition_report(transition)
    if completed_status is not None and report.attempt_status is not completed_status:
        # **실패 유형은 새 보고에도 들고 갑니다.** 버리면 재시도로 넘긴 실패가
        # error_type=none 인 정상 처리로 집계됩니다.
        return DispatchExecutionReport(
            attempt_status=completed_status,
            error_type=failure or report.error_type,
        )
    if report.error_type is None and failure is not None:
        return replace(report, error_type=failure)
    return report


def _transition_report(transition: DurableTransition | None) -> DispatchExecutionReport:
    if isinstance(transition, RetryFailureTransition):
        return DispatchExecutionReport(
            attempt_status=AttemptStatus.RETRYABLE_FAILURE,
            error_type=observable_error_type(transition.attempt.failure),
        )
    if isinstance(transition, TerminalTransition):
        return DispatchExecutionReport(
            attempt_status=transition.status,
            error_type=observable_error_type(transition.failure),
        )
    if isinstance(transition, UnknownTransition):
        return DispatchExecutionReport(
            attempt_status=AttemptStatus.UNKNOWN_APPLY_RESULT,
            error_type=observable_error_type(transition.failure),
        )
    if isinstance(transition, PreparedTransition):
        return DispatchExecutionReport(attempt_status=AttemptStatus.PREPARED)
    if isinstance(transition, LaneBlockTransition):
        return DispatchExecutionReport(
            lane_status=transition.status,
            error_type=observable_error_type(transition.failure),
        )
    return DispatchExecutionReport()


@dataclass(frozen=True, slots=True)
class PendingAttempt:
    run_key: Tsid
    note_id: Tsid
    from_sequence: int
    to_sequence: int
    retry_count: int = 0
    failure: str | None = None

    @classmethod
    def from_retry(cls, attempt: PreparedAttempt) -> "PendingAttempt":
        if attempt.status is not AttemptStatus.RETRYABLE_FAILURE:
            raise ValueError("payload 전 retry attempt가 필요합니다")
        return cls(
            attempt.run_key,
            attempt.note_id,
            attempt.from_sequence,
            attempt.to_sequence,
            attempt.retry_count,
            attempt.failure,
        )

    def failed(self, failure: str) -> PreparedAttempt:
        return PreparedAttempt(
            self.run_key,
            self.note_id,
            self.from_sequence,
            self.to_sequence,
            None,
            None,
            None,
            AttemptStatus.RETRYABLE_FAILURE,
            self.retry_count + 1,
            failure,
        )

    def durable_retry(self) -> PreparedAttempt:
        if self.retry_count < 1 or self.failure is None:
            raise ValueError("저장된 retry attempt가 필요합니다")
        return PreparedAttempt(
            self.run_key,
            self.note_id,
            self.from_sequence,
            self.to_sequence,
            None,
            None,
            None,
            AttemptStatus.RETRYABLE_FAILURE,
            self.retry_count,
            self.failure,
        )

    def prepared(
        self, snapshot: ClassificationSnapshot, prepared: PreparedApply
    ) -> PreparedAttempt:
        return PreparedAttempt(
            self.run_key,
            self.note_id,
            self.from_sequence,
            self.to_sequence,
            snapshot.snapshot_key,
            prepared.payload,
            prepared.payload_hash,
            AttemptStatus.PREPARED,
            self.retry_count,
            None,
        )


@dataclass(frozen=True, slots=True)
class ExpectedSnapshot:
    boundary_sequence: int | None
    minimum_max_sequence: int


@dataclass(slots=True)
class ExecutionCycle:
    pending: PendingAttempt
    prepared: PreparedAttempt | None = None
