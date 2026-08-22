# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *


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

    async def apply(self, note_id: Tsid, *, run_key: Tsid, payload: bytes) -> ApplyResult:
        self.apply_calls.append((note_id, run_key, payload))
        return _take(self.applies)

    async def recover(
        self, note_id: Tsid, *, run_key: Tsid, expected_payload_hash: str
    ) -> ApplyResult | None:
        self.recovery_calls.append((note_id, run_key, expected_payload_hash))
        return _take(self.recoveries)


class _ScriptedClassifier(FakeContextClassifier):
    def __init__(self, steps: list[ClassificationResult | BaseException]) -> None:
        super().__init__(_result())
        self.steps = steps

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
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
        run_key: Tsid,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
        self.calls.append((snapshot, result, run_key, run_started_at, run_completed_at))
        return _take(self.steps)


class _PagingSource(FakeLiveSource):
    def __init__(self, segments: tuple[CommittedSegment, ...], boundary: int) -> None:
        discovery = MeetingDiscovery(NOTE, True, boundary, boundary)
        super().__init__((discovery,))
        self._segments = segments
        self._boundary = boundary

    async def segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        self.segment_calls.append((note_id, after_sequence))
        remaining = tuple(item for item in self._segments if item.sequence > after_sequence)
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
    source: FakeLiveSource | None = None,
    runs: FakeLiveRuns | None = None,
    classifier: FakeContextClassifier | None = None,
    codec: ApplyPayloadCodec | None = None,
    repository: FakeLiveProgressRepository | None = None,
    clock: _Clock | None = None,
    run_keys: _RunKeys | None = None,
    deadlines: _Deadlines | None = None,
    running: Running | None = None,
) -> LiveDispatchService:
    return LiveDispatchService(
        source or FakeLiveSource((_discovery(),), {NOTE: _page()}),
        runs or _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]),
        classifier or FakeContextClassifier(_result()),
        codec or FakeApplyPayloadCodec(PreparedApply(PAYLOAD, PAYLOAD_HASH)),
        repository or FakeLiveProgressRepository(),
        _Tokenizer(),
        running or Running(),
        clock=clock or _Clock(NOW, NOW, COMPLETED),
        run_key_factory=run_keys or _RunKeys(RUN),
        deadline=deadlines or _Deadlines(),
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
    "_take",
    "_service",
]
