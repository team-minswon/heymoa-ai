"""실시간 cycle 밖의 색인 작업 — 끝난 회의의 마지막 명제와 임베딩을 따라잡습니다."""

# ruff: noqa: F403, F405, I001
from datetime import timedelta

import anyio

from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.application.interfaces.proposal_index import EmbeddingFill
from heymoa.application.services.live_dispatch.indexing import LiveIndexService
from tests.doubles.ports import Deleted
from heymoa.application.interfaces.deleted_notes import DeletedNotes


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
    repository: FakeLiveProgressRepository,
    index: _Index,
    runs: _ScriptedRuns | None = None,
    deleted: DeletedNotes | None = None,
) -> LiveIndexService:
    return LiveIndexService(
        runs or _ScriptedRuns(snapshots=[_snapshot(ended=True)]),
        repository,
        index,
        lane=LANE,
        deleted_notes=deleted or Deleted(),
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


async def test_지운_노트의_404는_표식을_따라_다시_정리하고_실패로_세지_않습니다() -> None:
    """server 가 지운 노트입니다. 경보가 아니고, 대기열에는 행이 지워져 다시 안 듭니다 (APP-711)."""
    deleted = Deleted(NOTE)
    runs = _ScriptedRuns(snapshots=[LiveSnapshotStoppedError("404")])

    report = await _service_with(_ended_repository(), _Index(), runs, deleted).tick()

    assert (deleted.checked, report.deleted_notes, report.failures) == ([NOTE], (NOTE,), ())


async def test_표식이_없는_404는_대기열에서_빼고_실패로_셉니다() -> None:
    """삭제 메시지가 아직 안 온 경합입니다. 빼지 않으면 앞자리를 차지해 뒤 회의가 안 듭니다."""
    deleted = Deleted()
    repository = _ended_repository()
    runs = _ScriptedRuns(snapshots=[LiveSnapshotStoppedError("404")])

    report = await _service_with(repository, _Index(), runs, deleted).tick()

    assert (deleted.checked, report.deleted_notes) == ([NOTE], ())
    assert await repository.find_unindexed_notes(8) == ()


async def test_계약_위반은_지운_노트인지_묻지_않습니다() -> None:
    deleted = Deleted(NOTE)
    runs = _ScriptedRuns(snapshots=[LiveContractError("범위")])

    await _service_with(_ended_repository(), _Index(), runs, deleted).tick()

    assert deleted.checked == []


async def test_표식을_못_읽어도_뒤의_회의를_봅니다() -> None:
    """한 회의의 DB 실패로 주기를 끝내면 그 뒤 회의가 이 주기에 색인되지 않습니다."""

    class _Broken(Deleted):
        async def purge_if_deleted(self, note_id: Tsid) -> bool:
            raise ConnectionError("db")

    other = parse_tsid("0K9GVJT2C4Q2F")
    repository = _ended_repository()
    repository.progress[other] = LiveProgress(other, 1, 1)
    repository.processed_at[other] = repository.now + timedelta(seconds=1)
    runs = _ScriptedRuns(
        snapshots=[LiveSnapshotStoppedError("404"), _snapshot(ended=True, note_id=other)]
    )

    report = await _service_with(repository, _Index(), runs, _Broken()).tick()

    assert (report.indexed_notes, [f.stage for f in report.failures]) == (1, ["index"])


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


class _HeldSnapshot(_ScriptedRuns):
    """놓아 줄 때까지 스냅숏 읽기가 끝나지 않습니다."""

    def __init__(self) -> None:
        super().__init__(snapshots=[_snapshot(ended=True), _snapshot(ended=True)])
        self.release = anyio.Event()

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        snapshot = await super().load_batch_snapshot(
            note_id, from_sequence=from_sequence, to_sequence=to_sequence
        )
        await self.release.wait()
        return snapshot


async def test_일하는_동안에는_표시하지_않아_도중에_죽어도_다음_주기가_다시_듭니다() -> None:
    """먼저 표시하면 그 사이 프로세스가 죽은 끝난 회의가 대기열에서 영영 빠집니다."""
    repository, runs = _ended_repository(), _HeldSnapshot()

    with anyio.fail_after(5):
        async with anyio.create_task_group() as group:
            group.start_soon(_service_with(repository, _Index(), runs).tick)
            await anyio.wait_all_tasks_blocked()
            pending = await repository.find_unindexed_notes(8)
            runs.release.set()

    assert [note.note_id for note in pending] == [NOTE]
