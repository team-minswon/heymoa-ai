import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from anyio import fail_after

from heymoa.application.dto.live_dispatch import (
    LiveProgress,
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
from heymoa.application.services.live_dispatch.candidates import (
    DispatchCandidate,
    load_candidates,
)
from heymoa.application.services.live_dispatch.deadlines import Deadline
from heymoa.application.services.live_dispatch.execution import AttemptExecutor
from heymoa.application.services.live_dispatch.models import ExpectedSnapshot, PendingAttempt
from heymoa.application.services.live_dispatch.validation import (
    validate_discovery,
    validate_page,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = ["LiveDispatchService"]

logger = logging.getLogger(__name__)


def _fail_after(seconds: float) -> AbstractContextManager[Any]:
    return fail_after(seconds)


def _shielded_fail_after(seconds: float) -> AbstractContextManager[Any]:
    return fail_after(seconds, shield=True)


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
        reconciliation_deadline: Deadline = _shielded_fail_after,
        enabled: bool = True,
    ) -> None:
        self._deps = _Dependencies(source, repository, tokenizer, running)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._new_run_key = run_key_factory
        self._enabled = enabled
        self._executor = AttemptExecutor(
            runs,
            classifier,
            codec,
            repository,
            self._clock,
            deadline,
            reconciliation_deadline,
        )

    async def tick(self) -> None:
        if not self._enabled:
            return
        candidates = await load_candidates(self._deps.source, self._deps.repository)
        if candidates is None:
            return
        for candidate in candidates:
            try:
                async with self._deps.running.claim(str(candidate.note_id)) as claimed:
                    if claimed:
                        await self._tick_note(candidate)
            except Exception:  # noqa: BLE001
                logger.exception(
                    "실시간 note 처리를 격리했습니다",
                    extra={"note_id": str(candidate.note_id)},
                )
                continue

    async def _tick_note(self, candidate: DispatchCandidate) -> None:
        progress = await self._deps.repository.get(candidate.note_id)
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return
        attempt = await self._deps.repository.unresolved(candidate.note_id)
        if attempt is not None:
            await self._resume(attempt, progress)
            return
        try:
            if candidate.discovery is not None:
                validate_discovery(candidate.discovery, progress)
        except (LiveContractError, ValueError) as error:
            await self._block(candidate.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return
        if self._completed(progress):
            return
        await self._start(candidate.note_id, progress)

    async def _resume(self, attempt: PreparedAttempt, progress: LiveProgress | None) -> None:
        if attempt.status in (AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT):
            await self._executor.recover(attempt)
            return
        pending = PendingAttempt.from_retry(attempt)
        expected = ExpectedSnapshot(
            boundary_sequence=progress.boundary_sequence if progress else None,
            minimum_max_sequence=attempt.to_sequence,
        )
        await self._executor.execute(pending, expected)

    async def _start(self, note_id: Tsid, progress: LiveProgress | None) -> None:
        loaded = await self._load_page(note_id, progress)
        if loaded is None:
            return
        progress, page = loaded
        try:
            selection = select_batch(page, now=self._clock(), tokenizer=self._deps.tokenizer)
        except ValueError as error:
            await self._block(note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return
        if selection is None:
            return
        pending = PendingAttempt(
            self._new_run_key(),
            note_id,
            selection.segments[0].sequence,
            selection.segments[-1].sequence,
        )
        minimum = page.segments[-1].sequence if page.segments else pending.to_sequence
        expected = ExpectedSnapshot(progress.boundary_sequence, minimum)
        await self._executor.execute(pending, expected)

    async def _load_page(
        self, note_id: Tsid, progress: LiveProgress | None
    ) -> tuple[LiveProgress, SegmentPage] | None:
        progress = progress or LiveProgress(note_id, 0, None)
        page = await self._read_page(note_id, progress)
        if page is None:
            return None
        if progress.boundary_sequence is None and page.boundary_sequence is not None:
            saved = await self._executor.save_boundary(note_id, page.boundary_sequence)
            if not saved:
                return None
            progress = LiveProgress(
                note_id,
                progress.watermark_sequence,
                page.boundary_sequence,
                progress.lane_status,
                progress.lane_failure,
            )
        return progress, page

    async def _read_page(self, note_id: Tsid, progress: LiveProgress) -> SegmentPage | None:
        try:
            page = await self._deps.source.segments(
                note_id, after_sequence=progress.watermark_sequence
            )
            validate_page(note_id, page, progress)
            return page
        except LiveRetryableError:
            return None
        except LiveSnapshotStoppedError as error:
            await self._block(note_id, LaneStatus.STOPPED_NOT_FOUND, error)
        except LiveAuthError as error:
            await self._block(note_id, LaneStatus.BLOCKED_AUTH, error)
        except (LiveContractError, ValueError) as error:
            await self._block(note_id, LaneStatus.BLOCKED_CONTRACT, error)
        return None

    @staticmethod
    def _completed(progress: LiveProgress | None) -> bool:
        return (
            progress is not None
            and progress.boundary_sequence is not None
            and progress.watermark_sequence == progress.boundary_sequence
        )

    async def _block(self, note_id: Tsid, status: LaneStatus, error: BaseException) -> None:
        await self._deps.repository.block_lane(note_id, status=status, failure=type(error).__name__)
