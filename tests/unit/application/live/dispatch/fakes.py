from collections.abc import Callable
from dataclasses import replace

from heymoa.application.dto.live.dispatch import LiveNoteStateDto
from heymoa.application.dto.live.utterance import UtteranceDto

# ruff: noqa: F403, F405, I001
from heymoa.application.interfaces.deletion.deleted_notes import DeletedNoteRepository
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.search.proposal_index import (
    EmbeddingFillDto,
    ProposalIndexWriter,
)
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.interfaces.search.transcript_units import (
    BatchUnitDto,
    TranscriptUnitRepository,
)
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch import (
    DispatchClocks,
    DispatchPolicy,
    DispatchPorts,
)
from tests.doubles.ports import Deleted
from tests.factories.policies import LANE
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.infrastructure.policies.loading import load_policies

from tests.unit.application.live.dispatch.data import *

JUDGEMENT = load_policies().live.judge
CONTEXT_LINES = load_policies().live.max_context_segments


class _RecordingUnits(TranscriptUnitRepository):
    def __init__(self, error: BaseException | None = None, *, superseded: bool = False) -> None:
        self.recorded: list[BatchUnitDto] = []
        self._error = error
        self._superseded = superseded

    async def save_batch(self, unit: BatchUnitDto) -> bool:
        self.recorded.append(unit)
        if self._error is not None:
            raise self._error
        return not self._superseded

    async def find_lines(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[UtteranceDto, ...]:
        if self._error is not None:
            raise self._error
        lines = {
            line.sequence: line
            for unit in self.recorded
            if unit.note_id == note_id
            for line in unit.segments
            if from_sequence <= line.sequence <= to_sequence
        }
        return tuple(lines[sequence] for sequence in sorted(lines))


class _RecordingIndex(ProposalIndexWriter):
    """cycle 이 색인에 넣은 명제와 임베딩 요청을 적습니다."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.upserts: list[tuple[Tsid, tuple[ProposalDto, ...]]] = []
        self.fills: list[tuple[Tsid, int]] = []
        self._error = error

    async def upsert_all(self, note_id: Tsid, proposals: Sequence[ProposalDto]) -> None:
        self.upserts.append((note_id, tuple(proposals)))
        if self._error is not None:
            raise self._error

    async def update_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFillDto:
        self.fills.append((note_id, limit))
        return EmbeddingFillDto(0, pending=False)

    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        return ()


class _ScriptedRuns(FakeLiveRuns):
    def __init__(
        self,
        *,
        snapshots: Sequence[LiveSnapshotDto | BaseException] | None = None,
        applies: Sequence[ApplyResultDto | BaseException] | None = None,
        recoveries: Sequence[ApplyResultDto | None | BaseException] | None = None,
    ) -> None:
        super().__init__()
        self.snapshots = list(snapshots or [])
        self.applies = list(applies or [])
        self.recoveries = list(recoveries or [])
        self.snapshot_calls: list[tuple[Tsid, int, int]] = []
        self.batch_snapshot_calls: list[tuple[Tsid, int, int]] = []

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        self.snapshot_calls.append((note_id, from_sequence, to_sequence))
        return _take(self.snapshots)

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        self.batch_snapshot_calls.append((note_id, from_sequence, to_sequence))
        return replace(_take(self.snapshots), window=(), context_from_sequence=None)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResultDto:
        self.apply_calls.append((note_id, run_key, payload))
        return _take(self.applies)

    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResultDto | None:
        self.recovery_calls.append((note_id, run_key))
        return _take(self.recoveries)


class _ScriptedClassifier(FakeContextClassifier):
    def __init__(self, steps: list[ClassificationResultDto | BaseException]) -> None:
        super().__init__(_result())
        self.steps = steps

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        self.calls.append((snapshot, run_key))
        return _take(self.steps)


class _ScriptedWriter(FakeApplyRequestWriter):
    def __init__(self, steps: list[bytes | BaseException]) -> None:
        super().__init__(PAYLOAD)
        self.steps = steps

    async def write(self, snapshot: LiveSnapshotDto, result: ClassificationResultDto) -> bytes:
        self.calls.append((snapshot, result))
        return _take(self.steps)


class _ScriptedSource(FakeLiveSource):
    """page 대신 예외를 낼 수 있는 source 입니다."""

    def __init__(
        self,
        discoveries: tuple[MeetingDiscoveryDto, ...] = (),
        pages: dict[Tsid, SegmentPageDto | BaseException] | None = None,
        *,
        discovery_error: BaseException | None = None,
    ) -> None:
        super().__init__(discoveries)
        self.scripted = pages or {}
        self.discovery_error = discovery_error

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscoveryDto, ...]:
        if self.discovery_error is not None:
            raise self.discovery_error
        return await super().discover_meetings(following)

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        self.segment_calls.append((note_id, after_sequence))
        step = self.scripted[note_id]
        if isinstance(step, BaseException):
            raise step
        return step


def _take[T](steps: list[T | BaseException]) -> T:
    step = steps.pop(0)
    if isinstance(step, BaseException):
        raise step
    return step


class _FailingSource(FakeLiveSource):
    def __init__(self, error: BaseException) -> None:
        super().__init__((_discovery(),))
        self.error = error

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        self.segment_calls.append((note_id, after_sequence))
        raise self.error


class _Now:
    """`clock` 대역입니다. 테스트가 시각을 옮깁니다."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class _CountingStates(FakeLiveProgresses):
    """잠그기 전 상태를 읽은 회의 수를 셉니다. 대기 칸이 다시 들 시각을 정해 둘 수 있습니다.

    `stale_watermark` 를 주면 그 워터마크로 읽힌 낡은 상태를 냅니다. 다른 인스턴스가 그 뒤에 진행한 자리입니다.
    """

    def __init__(
        self,
        progress: dict[Tsid, LiveProgressDto],
        *,
        next_waiting_at: datetime | None = None,
        stale_watermark: int | None = None,
    ) -> None:
        super().__init__(progress)
        self.state_reads = 0
        self._fixed_waiting_at = next_waiting_at
        self._stale_watermark = stale_watermark

    async def find_states_by_note_ids(
        self, note_ids: Sequence[Tsid]
    ) -> dict[Tsid, LiveNoteStateDto]:
        self.state_reads += len(note_ids)
        states = await super().find_states_by_note_ids(note_ids)
        return {key: self._as_read(state) for key, state in states.items()}

    def _as_read(self, state: LiveNoteStateDto) -> LiveNoteStateDto:
        progress = state.progress
        if self._stale_watermark is not None and progress is not None:
            progress = replace(progress, watermark_sequence=self._stale_watermark)
        waiting = self._fixed_waiting_at or state.next_waiting_at
        return replace(state, progress=progress, next_waiting_at=waiting)


def _service(
    *,
    source: LiveSource | None = None,
    runs: LiveRuns | None = None,
    classifier: ContextClassifier | None = None,
    writer: ApplyRequestWriter | None = None,
    repository: LiveProgressRepository | None = None,
    clock: Callable[[], datetime] | None = None,
    monotonic: Callable[[], float] | None = None,
    run_keys: _RunKeys | None = None,
    units: TranscriptUnitRepository | None = None,
    index: ProposalIndexWriter | None = None,
    judge: PropositionJudge | None = None,
    judgement: JudgementPolicy = JUDGEMENT,
    deleted_notes: DeletedNoteRepository | None = None,
    lane: LiveLanePolicy = LANE,
    max_concurrency: int = 4,
    endpoints: RelationProgress | None = None,
) -> LiveDispatchService:
    return LiveDispatchService(
        DispatchPorts(
            source or FakeLiveSource((_discovery(),), {NOTE: _page()}),
            runs
            or _ScriptedRuns(
                snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
            ),
            classifier or FakeContextClassifier(_result()),
            writer or FakeApplyRequestWriter(PAYLOAD),
            repository or FakeLiveProgresses(),
            _Tokenizer(),
            units or _RecordingUnits(),
            index or _RecordingIndex(),
            deleted_notes or Deleted(),
            judge=judge,
            endpoints=endpoints,
        ),
        DispatchPolicy(
            lane.model_copy(update={"max_concurrency": max_concurrency}), judgement, CONTEXT_LINES
        ),
        DispatchClocks(
            clock or _Clock(NOW),
            monotonic or _Monotonic(*range(200)),
            run_keys or _RunKeys(RUN, RUN_2),
        ),
    )


__all__ = [
    "LANE",
    "_ScriptedRuns",
    "_ScriptedClassifier",
    "_ScriptedWriter",
    "_ScriptedSource",
    "_RecordingUnits",
    "_RecordingIndex",
    "_FailingSource",
    "_service",
]
