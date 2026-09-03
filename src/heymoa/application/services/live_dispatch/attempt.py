"""한 회의의 이번 시도가 어디까지 왔나입니다."""

from dataclasses import dataclass

from heymoa.application.dto.live.dispatch import PreparedApply, PreparedAttempt
from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus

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

    def as_failed(self, failure: str) -> PreparedAttempt:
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

    def as_durable_retry(self) -> PreparedAttempt:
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

    def as_prepared(self, snapshot: LiveSnapshot, prepared: PreparedApply) -> PreparedAttempt:
        return PreparedAttempt(
            self.run_key,
            self.note_id,
            self.from_sequence,
            self.to_sequence,
            # 스냅샷 키는 계약에서 사라졌습니다. 원장 칸과 함께 다음 단계가 지웁니다.
            None,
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
