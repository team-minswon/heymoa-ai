from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import ApplyResult, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveRetryableError,
    LiveSnapshotRequeryError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.services.live_dispatch.models import (
    ExecutionCycle,
    ExpectedSnapshot,
    PendingAttempt,
)
from heymoa.application.services.live_dispatch.validation import validate_snapshot
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

DEADLINE_SECONDS = 8.0
MAX_FAILURES = 3


class Deadline(Protocol):
    def __call__(self, seconds: float) -> AbstractContextManager[object]: ...


@dataclass(frozen=True, slots=True)
class ExecutionDependencies:
    runs: LiveRuns
    classifier: ContextClassifier
    codec: ApplyPayloadCodec
    repository: LiveProgressRepository


class AttemptExecutor:
    def __init__(
        self,
        dependencies: ExecutionDependencies,
        clock: Callable[[], datetime],
        deadline: Deadline,
    ) -> None:
        self._deps = dependencies
        self._clock = clock
        self._deadline = deadline

    async def execute(self, pending: PendingAttempt, expected: ExpectedSnapshot) -> None:
        cycle = ExecutionCycle(pending)
        try:
            with self._deadline(DEADLINE_SECONDS):
                await self._execute(cycle, expected)
        except TimeoutError as error:
            if cycle.prepared is None:
                await self._retry(cycle.pending, error)
            else:
                await self._unknown(cycle.prepared, error)

    async def recover(self, attempt: PreparedAttempt) -> None:
        try:
            with self._deadline(DEADLINE_SECONDS):
                await self._recover(attempt)
        except TimeoutError:
            return

    async def _execute(self, cycle: ExecutionCycle, expected: ExpectedSnapshot) -> None:
        snapshot = await self._snapshot(cycle.pending, expected)
        if snapshot is None:
            return
        classified = await self._classify(cycle.pending, snapshot)
        if classified is None:
            return
        result, started_at, completed_at = classified
        prepared = await self._prepare(cycle.pending, snapshot, result, started_at, completed_at)
        if prepared is None:
            return
        await self._save_prepared(cycle.pending, prepared)
        cycle.prepared = prepared
        await self._apply(prepared)

    async def _snapshot(
        self, pending: PendingAttempt, expected: ExpectedSnapshot
    ) -> ClassificationSnapshot | None:
        try:
            snapshot = await self._deps.runs.snapshot(
                pending.note_id,
                from_sequence=pending.from_sequence,
                to_sequence=pending.to_sequence,
            )
            validate_snapshot(pending, snapshot, expected)
            return snapshot
        except LiveSnapshotRequeryError as error:
            if pending.retry_count:
                await self._terminal(pending.durable_retry(), AttemptStatus.STALE, error, None)
        except LiveSnapshotStoppedError as error:
            await self._block(pending.note_id, LaneStatus.STOPPED_NOT_FOUND, error)
        except LiveAuthError as error:
            await self._block(pending.note_id, LaneStatus.BLOCKED_AUTH, error)
        except LiveContractError as error:
            await self._block(pending.note_id, LaneStatus.BLOCKED_CONTRACT, error)
        except LiveRetryableError as error:
            await self._retry(pending, error)
        return None

    async def _classify(
        self, pending: PendingAttempt, snapshot: ClassificationSnapshot
    ) -> tuple[ClassificationResult, datetime, datetime] | None:
        started_at = self._clock()
        try:
            result = await self._deps.classifier.classify(snapshot, run_key=pending.run_key)
        except Exception as error:  # noqa: BLE001
            await self._retry(pending, error)
            return None
        return result, started_at, self._clock()

    async def _prepare(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        started_at: datetime,
        completed_at: datetime,
    ) -> PreparedAttempt | None:
        try:
            prepared = await self._deps.codec.prepare(
                snapshot,
                result,
                run_key=pending.run_key,
                run_started_at=started_at,
                run_completed_at=completed_at,
            )
            return pending.prepared(snapshot, prepared)
        except Exception as error:  # noqa: BLE001
            await self._block(pending.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return None

    async def _save_prepared(self, pending: PendingAttempt, prepared: PreparedAttempt) -> None:
        if pending.retry_count:
            await self._deps.repository.promote_prepared(prepared)
        else:
            await self._deps.repository.save_prepared(prepared)

    async def _recover(self, attempt: PreparedAttempt) -> None:
        try:
            payload, payload_hash = self._payload(attempt)
            result = await self._deps.runs.recover(
                attempt.note_id,
                run_key=attempt.run_key,
                expected_payload_hash=payload_hash,
            )
            if result is None:
                await self._apply(attempt, payload)
            else:
                await self._apply_result(attempt, result)
        except LiveRecoveryTransientError:
            return
        except LiveAuthError as error:
            await self._block(attempt.note_id, LaneStatus.BLOCKED_AUTH, error)
        except LiveContractError as error:
            await self._block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error)

    async def _apply(self, attempt: PreparedAttempt, payload: bytes | None = None) -> None:
        try:
            body = payload if payload is not None else self._payload(attempt)[0]
            result = await self._deps.runs.apply(
                attempt.note_id, run_key=attempt.run_key, payload=body
            )
            await self._apply_result(attempt, result)
        except LiveRetryableError:
            return
        except LiveUnknownApplyResultError as error:
            await self._unknown(attempt, error)
        except LiveAuthError as error:
            await self._block(attempt.note_id, LaneStatus.BLOCKED_AUTH, error)
        except LiveContractError as error:
            await self._block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error)

    async def _apply_result(self, attempt: PreparedAttempt, result: ApplyResult) -> None:
        outcomes = {
            ApplyStatus.APPLIED: (AttemptStatus.PROCESSED, attempt.to_sequence),
            ApplyStatus.PARTIAL_RECORDED: (AttemptStatus.PROCESSED, attempt.to_sequence),
            ApplyStatus.REJECTED_OUTPUT: (AttemptStatus.ABANDONED, attempt.to_sequence),
            ApplyStatus.REJECTED_STALE: (AttemptStatus.STALE, None),
        }
        outcome = outcomes.get(result.status)
        if outcome is None:
            await self._block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, result.failure)
            return
        await self._terminal(attempt, outcome[0], result.failure, outcome[1])

    async def _retry(self, pending: PendingAttempt, error: BaseException) -> None:
        failed = pending.failed(self._failure(error) or "retry")
        if failed.retry_count == MAX_FAILURES:
            await self._terminal(
                failed, AttemptStatus.ABANDONED, failed.failure, failed.to_sequence
            )
        else:
            await self._deps.repository.save_retryable_failure(failed)

    async def _unknown(self, attempt: PreparedAttempt, error: BaseException) -> None:
        await self._terminal(attempt, AttemptStatus.UNKNOWN_APPLY_RESULT, error, None)

    async def _terminal(
        self,
        attempt: PreparedAttempt,
        status: AttemptStatus,
        failure: BaseException | str | None,
        watermark: int | None,
    ) -> None:
        await self._deps.repository.commit_terminal(
            attempt,
            status=status,
            failure=self._failure(failure),
            watermark_sequence=watermark,
        )

    async def _block(
        self, note_id: Tsid, status: LaneStatus, failure: BaseException | str | None
    ) -> None:
        await self._deps.repository.block_lane(
            note_id,
            status=status,
            failure=self._failure(failure) or status.value,
        )

    @staticmethod
    def _payload(attempt: PreparedAttempt) -> tuple[bytes, str]:
        if attempt.payload is None or attempt.payload_hash is None:
            raise LiveContractError("recovery attempt에 payload가 없습니다")
        return attempt.payload, attempt.payload_hash

    @staticmethod
    def _failure(failure: BaseException | str | None) -> str | None:
        return type(failure).__name__ if isinstance(failure, BaseException) else failure
