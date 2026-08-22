from dataclasses import dataclass

from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedApply, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, BatchGate, LaneStatus

_OBSERVABLE_ERROR_TYPES = frozenset(
    {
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
        "RuntimeError",
        "TimeoutError",
        "TypeError",
        "ValueError",
    }
)


def observable_error_type(value: str | None) -> str | None:
    return value if value in _OBSERVABLE_ERROR_TYPES else None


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


@dataclass(frozen=True, slots=True)
class DispatchTickReport:
    notes: tuple[DispatchNoteReport, ...] = ()
    discovery_blocked: bool = False


@dataclass(frozen=True, slots=True)
class DispatchExecutionReport:
    attempt_status: AttemptStatus | None = None
    lane_status: LaneStatus | None = None
    error_type: str | None = None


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
