from collections.abc import Callable
from dataclasses import replace

from heymoa.application.dto.live.utterance import Utterance

# ruff: noqa: F403, F405, I001
from heymoa.application.interfaces.deleted_notes import DeletedNotes
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.proposal_index import EmbeddingFill, ProposalIndex
from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.application.policies.runtime import LiveLanePolicy
from tests.doubles.ports import Deleted
from tests.factories.policies import LANE
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.services.relations.stage import RelationStage
from heymoa.infrastructure.policies.loading import load_policies

from tests.unit.application.live.dispatch.data import *

JUDGEMENT = load_policies().live.judge
CONTEXT_LINES = load_policies().live.max_context_segments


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

    async def load_lines(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[Utterance, ...]:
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


class _RecordingIndex(ProposalIndex):
    """cycle 이 색인에 넣은 명제와 임베딩 요청을 적습니다."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.upserts: list[tuple[Tsid, tuple[Proposal, ...]]] = []
        self.fills: list[tuple[Tsid, int]] = []
        self._error = error

    async def upsert_proposals(self, note_id: Tsid, proposals: Sequence[Proposal]) -> None:
        self.upserts.append((note_id, tuple(proposals)))
        if self._error is not None:
            raise self._error

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        self.fills.append((note_id, limit))
        return EmbeddingFill(0, pending=False)

    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        return ()


class _ScriptedRuns(FakeLiveRuns):
    def __init__(
        self,
        *,
        snapshots: Sequence[LiveSnapshot | BaseException] | None = None,
        applies: Sequence[ApplyResult | BaseException] | None = None,
        recoveries: Sequence[ApplyResult | None | BaseException] | None = None,
    ) -> None:
        super().__init__()
        self.snapshots = list(snapshots or [])
        self.applies = list(applies or [])
        self.recoveries = list(recoveries or [])
        self.snapshot_calls: list[tuple[Tsid, int, int]] = []
        self.batch_snapshot_calls: list[tuple[Tsid, int, int]] = []

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        self.snapshot_calls.append((note_id, from_sequence, to_sequence))
        return _take(self.snapshots)

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        self.batch_snapshot_calls.append((note_id, from_sequence, to_sequence))
        return replace(_take(self.snapshots), window=(), context_from_sequence=None)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        self.apply_calls.append((note_id, run_key, payload))
        return _take(self.applies)

    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResult | None:
        self.recovery_calls.append((note_id, run_key))
        return _take(self.recoveries)


class _ScriptedClassifier(FakeContextClassifier):
    def __init__(self, steps: list[ClassificationResult | BaseException]) -> None:
        super().__init__(_result())
        self.steps = steps

    async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
        self.calls.append((snapshot, run_key))
        return _take(self.steps)


class _ScriptedWriter(FakeApplyRequestWriter):
    def __init__(self, steps: list[bytes | BaseException]) -> None:
        super().__init__(PAYLOAD)
        self.steps = steps

    async def write(self, snapshot: LiveSnapshot, result: ClassificationResult) -> bytes:
        self.calls.append((snapshot, result))
        return _take(self.steps)


class _ScriptedSource(FakeLiveSource):
    """page 대신 예외를 낼 수 있는 source 입니다."""

    def __init__(
        self,
        discoveries: tuple[MeetingDiscovery, ...] = (),
        pages: dict[Tsid, SegmentPage | BaseException] | None = None,
        *,
        discovery_error: BaseException | None = None,
    ) -> None:
        super().__init__(discoveries)
        self.scripted = pages or {}
        self.discovery_error = discovery_error

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscovery, ...]:
        if self.discovery_error is not None:
            raise self.discovery_error
        return await super().discover_meetings(following)

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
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

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        self.segment_calls.append((note_id, after_sequence))
        raise self.error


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
    running: SingleFlight | None = None,
    units: TranscriptUnits | None = None,
    index: ProposalIndex | None = None,
    judge: PropositionJudge | None = None,
    judgement: JudgementPolicy = JUDGEMENT,
    deleted_notes: DeletedNotes | None = None,
    enabled: bool = True,
    lane: LiveLanePolicy = LANE,
    max_concurrency: int = 4,
    relations: RelationStage | None = None,
) -> LiveDispatchService:
    return LiveDispatchService(
        source or FakeLiveSource((_discovery(),), {NOTE: _page()}),
        runs or _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)]),
        classifier or FakeContextClassifier(_result()),
        writer or FakeApplyRequestWriter(PAYLOAD),
        repository or FakeLiveProgressRepository(),
        _Tokenizer(),
        running or Running(),
        units or _RecordingUnits(),
        index or _RecordingIndex(),
        judge=judge,
        judgement=judgement,
        deleted_notes=deleted_notes or Deleted(),
        clock=clock or _Clock(NOW),
        monotonic=monotonic or _Monotonic(*range(200)),
        run_key_factory=run_keys or _RunKeys(RUN, RUN_2),
        enabled=enabled,
        lane=lane,
        gate=lane.gate,
        max_concurrency=max_concurrency,
        context_lines=CONTEXT_LINES,
        relations=relations,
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
