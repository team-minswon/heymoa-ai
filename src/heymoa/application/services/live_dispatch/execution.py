from collections.abc import Callable
from datetime import datetime

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedAttempt
from heymoa.application.dto.live_transitions import BoundaryTransition, PreparedTransition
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
from heymoa.application.services.live_dispatch.models import ExpectedSnapshot, PendingAttempt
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
    ) -> None:
        self._runs = runs
        self._classifier = classifier
        self._codec = codec
        self._repository = repository
        self._clock = clock
        self._cycles = CycleRunner(repository, deadline, reconciliation_deadline)
        self._outcomes = OutcomeWriter(runs, repository)

    async def execute(self, pending: PendingAttempt, expected: ExpectedSnapshot) -> None:
        intent = CycleIntent(self._outcomes.timeout_retry(pending))

        async def action(current: CycleIntent) -> None:
            await self._execute(pending, expected, current)

        await self._cycles.run(action, intent)

    async def recover(self, attempt: PreparedAttempt) -> None:
        async def action(intent: CycleIntent) -> None:
            await self._outcomes.recover(attempt, intent)

        await self._cycles.run(action)

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> bool:
        transition = BoundaryTransition(note_id, boundary_sequence)

        async def action(intent: CycleIntent) -> None:
            intent.transition = transition
            await self._repository.save_boundary(note_id, boundary_sequence)

        return await self._cycles.run(action, CycleIntent(transition))

    async def _execute(
        self, pending: PendingAttempt, expected: ExpectedSnapshot, intent: CycleIntent
    ) -> None:
        snapshot = await self._snapshot(pending, expected, intent)
        if snapshot is None:
            return
        classified = await self._classify(pending, snapshot, intent)
        if classified is None:
            return
        result, started_at, completed_at = classified
        prepared = await self._prepare(pending, snapshot, result, started_at, completed_at, intent)
        if prepared is None:
            return
        intent.transition = PreparedTransition(prepared, promotion=bool(pending.retry_count))
        await self._save_prepared(pending, prepared)
        await self._outcomes.apply(prepared, intent)

    async def _snapshot(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
    ) -> ClassificationSnapshot | None:
        try:
            intent.transition = self._outcomes.timeout_retry(pending)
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
    ) -> tuple[ClassificationResult, datetime, datetime] | None:
        started_at = self._clock()
        try:
            intent.transition = self._outcomes.timeout_retry(pending)
            result = await self._classifier.classify(snapshot, run_key=pending.run_key)
        except TimeoutError:
            raise
        except Exception as error:  # noqa: BLE001
            await self._outcomes.retry(pending, error, intent)
            return None
        return result, started_at, self._clock()

    async def _prepare(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        started_at: datetime,
        completed_at: datetime,
        intent: CycleIntent,
    ) -> PreparedAttempt | None:
        try:
            intent.transition = self._outcomes.timeout_retry(pending)
            prepared = await self._codec.prepare(
                snapshot,
                result,
                run_key=pending.run_key,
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
