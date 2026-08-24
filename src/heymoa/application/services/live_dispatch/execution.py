from collections.abc import Callable
from datetime import datetime

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedAttempt
from heymoa.application.dto.live_transitions import (
    BoundaryTransition,
    DurableTransition,
    LaneBlockTransition,
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotRequeryError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.services.live_dispatch.deadlines import (
    CycleIntent,
    CycleRunner,
    Deadline,
)
from heymoa.application.services.live_dispatch.models import (
    DispatchExecutionReport,
    DispatchTimings,
    ExpectedSnapshot,
    PendingAttempt,
    observable_error_type,
)
from heymoa.application.services.live_dispatch.outcomes import OutcomeWriter
from heymoa.application.services.live_dispatch.validation import validate_snapshot
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus


class AttemptExecutor:
    def __init__(
        self,
        runs: LiveRuns,
        classifier: ContextClassifier,
        codec: ApplyPayloadCodec,
        repository: LiveProgressRepository,
        clock: Callable[[], datetime],
        deadline: Deadline,
        reconciliation_deadline: Deadline,
        monotonic: Callable[[], float],
    ) -> None:
        self._runs = runs
        self._classifier = classifier
        self._codec = codec
        self._repository = repository
        self._clock = clock
        self._monotonic = monotonic
        self._cycles = CycleRunner(repository, deadline, reconciliation_deadline)
        self._outcomes = OutcomeWriter(runs, repository)

    async def execute(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        timings: DispatchTimings,
    ) -> DispatchExecutionReport:
        intent = CycleIntent(self._outcomes.timeout_retry(pending))
        result: AttemptStatus | None = None

        async def action(current: CycleIntent) -> None:
            nonlocal result
            result = await self._execute(pending, expected, current, timings)

        await self._cycles.run(action, intent)
        return _execution_report(intent.transition, result)

    async def recover(
        self, attempt: PreparedAttempt, timings: DispatchTimings
    ) -> DispatchExecutionReport:
        result: AttemptStatus | None = None

        async def action(intent: CycleIntent) -> None:
            nonlocal result
            with timings.measure("recovery_ms", self._monotonic):
                result = await self._outcomes.recover(attempt, intent)

        intent = CycleIntent()
        await self._cycles.run(action, intent)
        report = _execution_report(intent.transition, result)
        if report.attempt_status is None and report.lane_status is None:
            return DispatchExecutionReport(attempt_status=attempt.status)
        return report

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> bool:
        transition = BoundaryTransition(note_id, boundary_sequence)

        async def action(intent: CycleIntent) -> None:
            intent.transition = transition
            await self._repository.save_boundary(note_id, boundary_sequence)

        return await self._cycles.run(action, CycleIntent(transition))

    async def _execute(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> AttemptStatus | None:
        snapshot = await self._snapshot(pending, expected, intent, timings)
        if snapshot is None:
            return None
        classified = await self._classify(pending, snapshot, intent, timings)
        if classified is None:
            return None
        result, started_at, completed_at = classified
        prepared = await self._prepare(
            pending, snapshot, result, started_at, completed_at, intent, timings
        )
        if prepared is None:
            return None
        intent.transition = PreparedTransition(prepared, promotion=bool(pending.retry_count))
        with timings.measure("prepared_persist_ms", self._monotonic):
            await self._save_prepared(pending, prepared)
        with timings.measure("apply_ms", self._monotonic):
            return await self._outcomes.apply(prepared, intent)

    async def _snapshot(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> ClassificationSnapshot | None:
        try:
            intent.transition = self._outcomes.timeout_retry(pending)
            with timings.measure("snapshot_ms", self._monotonic):
                snapshot = await self._runs.snapshot(
                    pending.note_id,
                    from_sequence=pending.from_sequence,
                    to_sequence=pending.to_sequence,
                )
            validate_snapshot(pending, snapshot, expected)
            await self._save_snapshot_boundary(pending, snapshot, expected, intent)
            return snapshot
        except LiveSnapshotRequeryError as error:
            if pending.retry_count:
                await self._outcomes.terminal(
                    pending.durable_retry(), AttemptStatus.STALE, error, None, intent
                )
            else:
                intent.transition = None
        except LiveSnapshotStoppedError as error:
            await self._outcomes.block(pending.note_id, LaneStatus.STOPPED_NOT_FOUND, error, intent)
        except LiveAuthError as error:
            await self._outcomes.block(pending.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self._outcomes.block(pending.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        except LiveRetryableError as error:
            await self._outcomes.retry(pending, error, intent)
        return None

    async def _save_snapshot_boundary(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
    ) -> None:
        if expected.boundary_sequence is None and snapshot.boundary_sequence is not None:
            intent.transition = BoundaryTransition(pending.note_id, snapshot.boundary_sequence)
            await self._repository.save_boundary(pending.note_id, snapshot.boundary_sequence)

    async def _classify(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> tuple[ClassificationResult, datetime, datetime] | None:
        started_at = _milliseconds(self._clock())
        try:
            intent.transition = self._outcomes.timeout_retry(pending)
            with timings.measure("model_ms", self._monotonic):
                result = await self._classifier.classify(
                    snapshot,
                    run_key=pending.run_key.to_string(),
                )
        except TimeoutError:
            raise
        except LiveContractError as error:
            await self._outcomes.block(
                pending.note_id,
                LaneStatus.BLOCKED_CONTRACT,
                error,
                intent,
            )
            return None
        except LiveRetryableError as error:
            await self._outcomes.retry(pending, error, intent)
            return None
        return result, started_at, _milliseconds(self._clock())

    async def _prepare(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        started_at: datetime,
        completed_at: datetime,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> PreparedAttempt | None:
        try:
            intent.transition = self._outcomes.timeout_retry(pending)
            with timings.measure("payload_prepare_ms", self._monotonic):
                prepared = await self._codec.prepare(
                    snapshot,
                    result,
                    run_key=pending.run_key.to_string(),
                    run_started_at=started_at,
                    run_completed_at=completed_at,
                )
            return pending.prepared(snapshot, prepared)
        except TimeoutError:
            raise
        except Exception as error:  # noqa: BLE001
            await self._outcomes.block(pending.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
            return None

    async def _save_prepared(self, pending: PendingAttempt, prepared: PreparedAttempt) -> None:
        if pending.retry_count:
            await self._repository.promote_prepared(prepared)
        else:
            await self._repository.save_prepared(prepared)


def _milliseconds(value: datetime) -> datetime:
    return value.replace(microsecond=value.microsecond // 1000 * 1000)


def _execution_report(
    transition: DurableTransition | None,
    completed_status: AttemptStatus | None,
) -> DispatchExecutionReport:
    report = _transition_report(transition)
    if completed_status is not None and report.attempt_status is not completed_status:
        return DispatchExecutionReport(attempt_status=completed_status)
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
