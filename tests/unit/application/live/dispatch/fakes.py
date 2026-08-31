# ruff: noqa: F403, F405, I001
from contextlib import AbstractContextManager

from anyio import CancelScope, fail_after

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.application.services.live_dispatch.deadlines import Deadline
from tests.unit.application.live.dispatch.data import *


def _reconciliation_deadline(seconds: float) -> AbstractContextManager[CancelScope]:
    return fail_after(seconds, shield=True)


class _RecordingUnits(TranscriptUnits):
    def __init__(self, error: BaseException | None = None, *, superseded: bool = False) -> None:
        self.recorded: list[BatchUnit] = []
        self._error = error
        self._superseded = superseded

    async def record_batch(self, unit: BatchUnit) -> bool:
        self.recorded.append(unit)
        if self._error is not None:
            raise self._error
        return not self._superseded


class _ScriptedRuns(FakeLiveRuns):
    def __init__(
        self,
        *,
        snapshots: Sequence[ClassificationSnapshot | BaseException] | None = None,
        applies: Sequence[ApplyResult | BaseException] | None = None,
        recoveries: Sequence[ApplyResult | None | BaseException] | None = None,
    ) -> None:
        super().__init__()
        self.snapshots = list(snapshots or [])
        self.applies = list(applies or [])
        self.recoveries = list(recoveries or [])
        self.snapshot_calls: list[tuple[Tsid, int, int]] = []

    async def snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot:
        self.snapshot_calls.append((note_id, from_sequence, to_sequence))
        return _take(self.snapshots)

    async def apply(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        self.apply_calls.append((note_id, run_key, payload))
        return _take(self.applies)

    async def recover(
        self, note_id: Tsid, *, run_key: str, expected_payload_hash: str
    ) -> ApplyResult | None:
        self.recovery_calls.append((note_id, run_key, expected_payload_hash))
        return _take(self.recoveries)


class _ScriptedClassifier(FakeContextClassifier):
    def __init__(self, steps: list[ClassificationResult | BaseException]) -> None:
        super().__init__(_result())
        self.steps = steps

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: str
    ) -> ClassificationResult:
        self.calls.append((snapshot, run_key))
        return _take(self.steps)


class _ScriptedCodec(FakeApplyPayloadCodec):
    def __init__(self, steps: list[PreparedApply | BaseException]) -> None:
        super().__init__(PreparedApply(PAYLOAD, PAYLOAD_HASH))
        self.steps = steps

    async def prepare(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
        self.calls.append((snapshot, result, run_key, run_started_at, run_completed_at))
        return _take(self.steps)


class _PagingSource(FakeLiveSource):
    def __init__(
        self,
        segments: tuple[CommittedSegment, ...],
        boundary: int,
        page_size: int | None = None,
    ) -> None:
        discovery = MeetingDiscovery(NOTE, True, boundary, boundary)
        super().__init__((discovery,))
        self._segments = segments
        self._boundary = boundary
        self._page_size = page_size

    async def segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        self.segment_calls.append((note_id, after_sequence))
        remaining = tuple(item for item in self._segments if item.sequence > after_sequence)
        if self._page_size is not None:
            remaining = remaining[: self._page_size]
        return SegmentPage(NOTE, True, self._boundary, remaining)


class _FailingSource(FakeLiveSource):
    def __init__(self, error: BaseException) -> None:
        super().__init__((_discovery(),))
        self.error = error

    async def segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        self.segment_calls.append((note_id, after_sequence))
        raise self.error


class _Crash(BaseException):
    pass


class _CrashAfterPrepared(FakeLiveProgressRepository):
    def __init__(self) -> None:
        super().__init__()
        self.crash = True

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        await super().save_prepared(attempt)
        if self.crash:
            self.crash = False
            raise _Crash


class _RecordingRepository(FakeLiveProgressRepository):
    def __init__(
        self,
        progress: dict[Tsid, LiveProgress] | None = None,
        attempts: dict[Tsid, PreparedAttempt] | None = None,
    ) -> None:
        super().__init__(progress, attempts)
        self.prepared_saves: list[PreparedAttempt] = []
        self.retry_saves: list[PreparedAttempt] = []
        self.promotions: list[PreparedAttempt] = []

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        self.prepared_saves.append(attempt)
        await super().save_prepared(attempt)

    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None:
        self.retry_saves.append(attempt)
        await super().save_retryable_failure(attempt)

    async def promote_prepared(self, attempt: PreparedAttempt) -> None:
        self.promotions.append(attempt)
        await super().promote_prepared(attempt)


def _take[T](steps: list[T | BaseException]) -> T:
    step = steps.pop(0)
    if isinstance(step, BaseException):
        raise step
    return step


def _service(
    *,
    source: LiveSource | None = None,
    runs: LiveRuns | None = None,
    classifier: ContextClassifier | None = None,
    codec: ApplyPayloadCodec | None = None,
    repository: LiveProgressRepository | None = None,
    clock: _Clock | None = None,
    monotonic: _Monotonic | None = None,
    run_keys: _RunKeys | None = None,
    deadlines: Deadline | None = None,
    reconcile_deadlines: Deadline | None = None,
    running: SingleFlight | None = None,
    units: TranscriptUnits | None = None,
    enabled: bool = True,
    max_concurrency: int = 4,
    token_threshold: int = 150,
    time_threshold_seconds: float = 15.0,
) -> LiveDispatchService:
    return LiveDispatchService(
        source or FakeLiveSource((_discovery(),), {NOTE: _page()}),
        runs or _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]),
        classifier or FakeContextClassifier(_result()),
        codec or FakeApplyPayloadCodec(PreparedApply(PAYLOAD, PAYLOAD_HASH)),
        repository or FakeLiveProgressRepository(),
        _Tokenizer(),
        running or Running(),
        units or _RecordingUnits(),
        clock=clock or _Clock(NOW, NOW, COMPLETED),
        monotonic=monotonic or _Monotonic(*range(200)),
        run_key_factory=run_keys or _RunKeys(RUN),
        deadline=deadlines or _Deadlines(),
        reconciliation_deadline=reconcile_deadlines or _reconciliation_deadline,
        enabled=enabled,
        max_concurrency=max_concurrency,
        token_threshold=token_threshold,
        time_threshold_seconds=time_threshold_seconds,
    )


__all__ = [
    "_ScriptedRuns",
    "_ScriptedClassifier",
    "_ScriptedCodec",
    "_PagingSource",
    "_FailingSource",
    "_Crash",
    "_CrashAfterPrepared",
    "_RecordingRepository",
    "_RecordingUnits",
    "_take",
    "_service",
]
