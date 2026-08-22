from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime

from anyio import fail_after

from heymoa.application.dto.live_dispatch import (
    LiveProgress,
    MeetingDiscovery,
    PreparedAttempt,
    SegmentPage,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.policies.live_batching import select_batch
from heymoa.application.services.live_dispatch.execution import (
    AttemptExecutor,
    Deadline,
    ExecutionDependencies,
)
from heymoa.application.services.live_dispatch.models import ExpectedSnapshot, PendingAttempt
from heymoa.application.services.live_dispatch.validation import (
    validate_discovery,
    validate_page,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = ["LiveDispatchService"]


def _fail_after(seconds: float) -> AbstractContextManager[object]:
    return fail_after(seconds)


@dataclass(frozen=True, slots=True)
class _Dependencies:
    source: LiveSource
    repository: LiveProgressRepository
    tokenizer: TokenCodec
    running: SingleFlight


class LiveDispatchService:
    def __init__(
        self,
        source: LiveSource,
        runs: LiveRuns,
        classifier: ContextClassifier,
        codec: ApplyPayloadCodec,
        repository: LiveProgressRepository,
        tokenizer: TokenCodec,
        running: SingleFlight,
        *,
        clock: Callable[[], datetime] | None = None,
        run_key_factory: Callable[[], Tsid] = new_tsid,
        deadline: Deadline = _fail_after,
    ) -> None:
        self._deps = _Dependencies(source, repository, tokenizer, running)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._new_run_key = run_key_factory
        execution = ExecutionDependencies(runs, classifier, codec, repository)
        self._executor = AttemptExecutor(execution, self._clock, deadline)

    async def tick(self) -> None:
        for discovery in await self._deps.source.discover():
            async with self._deps.running.claim(str(discovery.note_id)) as claimed:
                if claimed:
                    await self._tick_note(discovery)

    async def _tick_note(self, discovery: MeetingDiscovery) -> None:
        progress = await self._deps.repository.get(discovery.note_id)
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return
        try:
            progress = await self._sync_progress(discovery, progress)
        except (LiveContractError, ValueError) as error:
            await self._block(discovery.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return
        attempt = await self._deps.repository.unresolved(discovery.note_id)
        if attempt is not None:
            await self._resume(attempt, progress)
            return
        await self._start(discovery, progress)

    async def _sync_progress(
        self, discovery: MeetingDiscovery, progress: LiveProgress | None
    ) -> LiveProgress:
        validate_discovery(discovery)
        return await self._progress_for(discovery, progress)

    async def _resume(self, attempt: PreparedAttempt, progress: LiveProgress | None) -> None:
        if attempt.status in (AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT):
            await self._executor.recover(attempt)
            return
        pending = PendingAttempt.from_retry(attempt)
        expected = ExpectedSnapshot(
            boundary_sequence=progress.boundary_sequence if progress else None,
            max_sequence=None,
        )
        await self._executor.execute(pending, expected)

    async def _start(self, discovery: MeetingDiscovery, progress: LiveProgress | None) -> None:
        loaded = await self._load_page(discovery, progress)
        if loaded is None:
            return
        progress, page = loaded
        try:
            selection = select_batch(page, now=self._clock(), tokenizer=self._deps.tokenizer)
        except ValueError as error:
            await self._block(discovery.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return
        if selection is None:
            return
        pending = PendingAttempt(
            self._new_run_key(),
            discovery.note_id,
            selection.segments[0].sequence,
            selection.segments[-1].sequence,
        )
        expected = ExpectedSnapshot(discovery.boundary_sequence, discovery.max_sequence)
        await self._executor.execute(pending, expected)

    async def _load_page(
        self, discovery: MeetingDiscovery, progress: LiveProgress | None
    ) -> tuple[LiveProgress, SegmentPage] | None:
        try:
            validate_discovery(discovery)
            progress = await self._progress_for(discovery, progress)
            page = await self._deps.source.segments(
                discovery.note_id, after_sequence=progress.watermark_sequence
            )
            validate_page(discovery, page, progress.watermark_sequence)
            return progress, page
        except LiveRetryableError:
            return None
        except LiveSnapshotStoppedError as error:
            await self._block(discovery.note_id, LaneStatus.STOPPED_NOT_FOUND, error)
        except LiveAuthError as error:
            await self._block(discovery.note_id, LaneStatus.BLOCKED_AUTH, error)
        except (LiveContractError, ValueError) as error:
            await self._block(discovery.note_id, LaneStatus.BLOCKED_CONTRACT, error)
        return None

    async def _progress_for(
        self, discovery: MeetingDiscovery, progress: LiveProgress | None
    ) -> LiveProgress:
        if discovery.boundary_sequence is not None:
            return await self._deps.repository.save_boundary(
                discovery.note_id, discovery.boundary_sequence
            )
        return progress or LiveProgress(discovery.note_id, 0, None)

    async def _block(self, note_id: Tsid, status: LaneStatus, error: BaseException) -> None:
        await self._deps.repository.block_lane(note_id, status=status, failure=type(error).__name__)
