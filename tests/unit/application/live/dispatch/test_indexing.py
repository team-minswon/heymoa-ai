"""실시간 cycle 밖의 색인 작업 — 끝난 회의의 마지막 명제와 임베딩을 따라잡습니다."""

# ruff: noqa: F403, F405, I001
from datetime import timedelta

from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.application.interfaces.proposal_index import EmbeddingFill
from heymoa.application.services.live_dispatch.indexing import LiveIndexService


class _Index(_RecordingIndex):
    def __init__(self, unembedded: tuple[Tsid, ...] = (), error: BaseException | None = None):
        super().__init__(error)
        self.unembedded = unembedded

    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        return self.unembedded[:limit]


def _ended_repository() -> FakeLiveProgressRepository:
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    repository.processed_at[NOTE] = repository.now
    return repository


def _service_with(
    repository: FakeLiveProgressRepository, index: _Index, runs: _ScriptedRuns | None = None
) -> LiveIndexService:
    return LiveIndexService(
        runs or _ScriptedRuns(snapshots=[_snapshot(ended=True)]), repository, index, lane=LANE
    )


async def test_끝난_회의의_마지막_명제를_넣고_따라잡았다고_표시합니다() -> None:
    repository, index = _ended_repository(), _Index()
    runs = _ScriptedRuns(snapshots=[_snapshot(ended=True)])

    report = await _service_with(repository, index, runs).tick()

    assert (report.indexed_notes, runs.batch_snapshot_calls) == (1, [(NOTE, 1, 1)])
    assert index.upserts == [(NOTE, _snapshot(ended=True).proposals)]
    assert await repository.find_unindexed_notes(8) == ()


async def test_색인에_실패하면_표시하지_않아_다음_주기가_다시_듭니다() -> None:
    repository = _ended_repository()

    report = await _service_with(repository, _Index(error=RuntimeError("db"))).tick()

    assert [f.stage for f in report.failures] == ["index"]
    assert len(await repository.find_unindexed_notes(8)) == 1


async def test_표시_뒤에_새로_처리되면_다시_듭니다() -> None:
    repository = _ended_repository()
    await _service_with(repository, _Index()).tick()

    repository.processed_at[NOTE] = repository.now + timedelta(seconds=1)

    assert len(await repository.find_unindexed_notes(8)) == 1


async def test_진행_중인_회의는_다음_cycle_머리가_넣으므로_안_봅니다() -> None:
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, None)})
    repository.processed_at[NOTE] = repository.now

    assert await repository.find_unindexed_notes(8) == ()


async def test_임베딩이_빈_회의를_채웁니다() -> None:
    index = _Index(unembedded=(NOTE,))

    await _service_with(FakeLiveProgressRepository(), index).tick()

    assert index.fills == [(NOTE, LANE.embedding_batch)]


class _SlowIndex(_Index):
    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        raise TimeoutError


async def test_임베딩_호출마다_결과와_소요_시간을_보고합니다() -> None:
    report = await _service_with(
        FakeLiveProgressRepository(), _SlowIndex(unembedded=(NOTE,))
    ).tick()

    assert [(call.note_id, call.error_type) for call in report.embeddings] == [
        (NOTE, "TimeoutError")
    ]


async def test_서버에서_사라진_회의는_대기열에서_빼고_뒤의_회의를_막지_않습니다() -> None:
    repository = _ended_repository()
    runs = _ScriptedRuns(snapshots=[LiveSnapshotStoppedError("404")])

    report = await _service_with(repository, _Index(), runs).tick()

    assert [f.stage for f in report.failures] == ["index_dropped"]
    assert await repository.find_unindexed_notes(8) == ()


class _DeniedIndex(_Index):
    def __init__(self, unembedded: tuple[Tsid, ...]) -> None:
        super().__init__(unembedded)
        self.calls = 0

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        self.calls += 1
        raise LiveAuthError("401")


async def test_임베딩_자격_증명이_거절되면_재기동까지_다시_부르지_않습니다() -> None:
    index = _DeniedIndex(unembedded=(NOTE, parse_tsid("0K9GVJT2C4Q2E")))
    service = _service_with(FakeLiveProgressRepository(), index)

    await service.tick()
    await service.tick()

    assert index.calls == 1


async def test_서버가_스냅숏_자격_증명을_거절하면_재기동까지_다시_묻지_않습니다() -> None:
    """401 은 다시 부르지 않습니다. 표시를 안 해서 재기동 뒤에는 다시 듭니다."""
    repository = _ended_repository()
    runs = _ScriptedRuns(snapshots=[LiveAuthError("401"), _snapshot(ended=True)])
    service = _service_with(repository, _Index(), runs)

    first = await service.tick()
    await service.tick()

    assert ([f.stage for f in first.failures], len(runs.batch_snapshot_calls)) == (
        ["index_blocked"],
        1,
    )
    assert len(await repository.find_unindexed_notes(8)) == 1
