import asyncio

import pytest

from heymoa.application.dto.agendas import DueNoteDto, LinkRunDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import (
    LinkQueue,
    LinkStepError,
    LinkThreads,
    NoteAgendasError,
)
from heymoa.application.services.live_link.link_service import LiveLinkService
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().agendas.model_copy(
    update={"every_batches": 4, "relation_every_batches": 4}
)


class _Threads(LinkThreads):
    def __init__(self, *, fail: str = "") -> None:
        self.ran: list[str] = []
        self.deleted: list[Tsid] = []
        self.fail = fail

    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        return self._run("agenda")

    async def run_relations(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        return self._run("relation")

    async def delete_threads(self, note_id: Tsid) -> None:
        self.deleted.append(note_id)

    def _run(self, name: str) -> LinkRunDto:
        self.ran.append(name)
        if name == self.fail:
            raise NoteAgendasError("일시 장애")
        return LinkRunDto(False, True)


class _Queue(LinkQueue):
    def __init__(self, note: DueNoteDto) -> None:
        self.note = note
        self.closed: list[Tsid] = []
        self.released = 0
        self.extended: list[float] = []

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return True

    async def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        self.extended.append(seconds)
        return True

    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        self.released += 1

    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None: ...

    async def mark_relation_batches(self, note_id: Tsid, batches: int) -> None: ...

    async def find_due_notes(
        self, agenda_every: int, relation_every: int | None, limit: int
    ) -> tuple[DueNoteDto, ...]:
        return (self.note,)

    async def mark_closed(self, note_id: Tsid) -> None:
        self.closed.append(note_id)


async def _tick(note: DueNoteDto, threads: _Threads) -> _Queue:
    queue = _Queue(note)
    await LiveLinkService(queue, threads, POLICY).tick()
    return queue


async def test_할_차례인_thread_만_돌린다() -> None:
    threads = _Threads()
    await _tick(
        DueNoteDto(new_tsid(), 8, 100, agenda_settled_batches=4, relation_settled_batches=6),
        threads,
    )
    assert threads.ran == ["agenda"]


async def test_한쪽이_실패해도_다른_쪽은_돌고_담당을_쥔_채_돌아간다() -> None:
    threads = _Threads(fail="agenda")
    queue = await _tick(DueNoteDto(new_tsid(), 8, 100), threads)
    assert (sorted(threads.ran), queue.released) == (["agenda", "relation"], 0)


async def test_끝난_회의는_남은_구간을_돌리고_thread_를_지운다() -> None:
    note = DueNoteDto(
        new_tsid(), 9, 100, agenda_settled_batches=8, relation_settled_batches=8, ended=True
    )
    threads = _Threads()
    queue = await _tick(note, threads)
    assert (sorted(threads.ran), threads.deleted, queue.closed) == (
        ["agenda", "relation"],
        [note.note_id],
        [note.note_id],
    )


async def test_끝난_회의도_실패하면_마무리하지_않는다() -> None:
    note = DueNoteDto(new_tsid(), 9, 100, ended=True)
    threads = _Threads(fail="relation")
    queue = await _tick(note, threads)
    assert (threads.deleted, queue.closed) == ([], [])


class _Taken(_Queue):
    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return False


async def test_다른_태스크가_담당이면_돌리지_않는다() -> None:
    threads = _Threads()
    await LiveLinkService(_Taken(DueNoteDto(new_tsid(), 8, 100)), threads, POLICY).tick()
    assert threads.ran == []


class _ClaimBreaksFirst(_Queue):
    def __init__(self, *notes: DueNoteDto) -> None:
        super().__init__(notes[0])
        self.notes = notes

    async def find_due_notes(
        self, agenda_every: int, relation_every: int | None, limit: int
    ) -> tuple[DueNoteDto, ...]:
        return self.notes

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        if note_id == self.notes[0].note_id:
            raise RuntimeError("DB")
        return True


async def test_한_회의의_담당_잡기가_실패해도_다른_회의는_돈다() -> None:
    broken = DueNoteDto(new_tsid(), 8, 100, relation_settled_batches=8)
    fine = DueNoteDto(new_tsid(), 8, 100, relation_settled_batches=8)
    threads = _Threads()
    report = await LiveLinkService(_ClaimBreaksFirst(broken, fine), threads, POLICY).tick()
    assert (threads.ran, report.failures) == (["agenda"], ("claim:RuntimeError",))


class _UndeletableThreads(_Threads):
    async def delete_threads(self, note_id: Tsid) -> None:
        raise RuntimeError("checkpoint DB")


async def test_thread_를_지우지_못해도_마무리는_남긴다() -> None:
    """마무리를 안 남기면 다음 tick 이 그 회의를 다시 골라 끝 안건 호출과 쓰기를 되풀이합니다. checkpoint 만 남습니다."""
    note = DueNoteDto(
        new_tsid(), 9, 100, agenda_settled_batches=9, relation_settled_batches=9, ended=True
    )
    queue = await _tick(note, _UndeletableThreads())
    assert queue.closed == [note.note_id]


class _Unclosable(_Queue):
    async def mark_closed(self, note_id: Tsid) -> None:
        raise RuntimeError("DB")


async def test_마무리를_남기지_못하면_thread_를_지우지_않는다() -> None:
    """지운 뒤 다시 고르면 밀린 실행 없이 새로 돌아, 마무리가 이어지지 않고 처음부터 다시 돕니다."""
    note = DueNoteDto(
        new_tsid(), 9, 100, agenda_settled_batches=9, relation_settled_batches=9, ended=True
    )
    threads = _Threads()
    await LiveLinkService(_Unclosable(note), threads, POLICY).tick()
    assert threads.deleted == []


class _Unreleasable(_Queue):
    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        raise RuntimeError("DB")


async def test_담당을_놓지_못해도_tick_은_끝난다() -> None:
    """담당은 만료되면 넘어가므로, 놓기 실패가 같은 tick 의 보고를 날리지 않습니다."""
    note = DueNoteDto(new_tsid(), 8, 100, relation_settled_batches=8)
    report = await LiveLinkService(_Unreleasable(note), _Threads(), POLICY).tick()
    assert ([run.thread for run in report.runs], report.failures) == (
        ["agenda"],
        ("release:RuntimeError",),
    )


async def test_끝난_회의는_남은_묶음이_없어도_안건만_전사_전체로_다시_확정한다() -> None:
    note = DueNoteDto(
        new_tsid(), 9, 100, agenda_settled_batches=9, relation_settled_batches=9, ended=True
    )
    threads = _Threads()
    queue = await _tick(note, threads)
    assert (threads.ran, queue.closed) == (["agenda"], [note.note_id])


async def test_관계_스위치가_꺼지면_끝난_회의에서도_관계_thread_를_돌리지_않는다() -> None:
    note = DueNoteDto(new_tsid(), 9, 100, agenda_settled_batches=8, ended=True)
    threads = _Threads()
    await LiveLinkService(_Queue(note), threads, POLICY, relations_enabled=False).tick()
    assert threads.ran == ["agenda"]


async def test_한_thread_가_실패하면_그_thread_만_실패로_보고한다() -> None:
    report = await LiveLinkService(
        _Queue(DueNoteDto(new_tsid(), 8, 100)), _Threads(fail="relation"), POLICY
    ).tick()
    assert [(r.thread, r.error_type) for r in report.runs] == [
        ("agenda", None),
        ("relation", "NoteAgendasError"),
    ]


async def test_마무리_실패는_tick_보고에_남는다() -> None:
    """빠지면 관측이 그 tick 을 성공으로 그립니다."""
    note = DueNoteDto(
        new_tsid(), 9, 100, agenda_settled_batches=9, relation_settled_batches=9, ended=True
    )
    report = await LiveLinkService(_Queue(note), _UndeletableThreads(), POLICY).tick()
    assert (report.closed, report.failures) == (0, ("close:RuntimeError",))


class _LostThreads(_Threads):
    def _run(self, name: str) -> LinkRunDto:
        self.ran.append(name)
        return LinkRunDto(False, False, lost_claim=True)


async def test_담당을_잃은_끝난_회의는_닫지_않는다() -> None:
    """닫으면 넘겨받은 쪽의 thread checkpoint 를 지우고 마무리를 남겨, 적용 못 한 결과가 버려집니다."""
    note = DueNoteDto(new_tsid(), 9, 100, agenda_settled_batches=8, ended=True)
    threads = _LostThreads()
    queue = await _tick(note, threads)
    assert (threads.deleted, queue.closed) == ([], [])


async def test_끝난_회의는_끝점_변화만_남아도_관계를_마무리한다() -> None:
    note = DueNoteDto(
        new_tsid(),
        9,
        100,
        agenda_settled_batches=9,
        relation_settled_batches=9,
        ended=True,
        pending_endpoint_changes=1,
    )
    threads = _Threads()
    await _tick(note, threads)
    assert "relation" in threads.ran


class _StuckAtApply(_Threads):
    async def run_relations(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        raise LinkStepError("apply", NoteAgendasError("원장 장애"))


async def test_밀린_걸음을_보고에_실어_호출과_적용_실패를_가른다() -> None:
    report = await LiveLinkService(
        _Queue(DueNoteDto(new_tsid(), 8, 100)), _StuckAtApply(), POLICY
    ).tick()
    failed = [r for r in report.runs if r.thread == "relation"][0]
    assert (failed.failed_step, failed.error_type) == ("apply", "NoteAgendasError")


class _Hanging(_Threads):
    """모델 호출 중에 종료가 오는 자리입니다."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()

    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        self.started.set()
        await asyncio.Event().wait()
        raise AssertionError


async def test_연결_중에_취소되면_담당을_놓지_않고_기한만_줄인다() -> None:
    """그대로 두면 배포 때마다 회의 중 안건이 담당 기한만큼 멈추고, 바로 놓으면 끊긴 쪽의 남은 기록이
    넘겨받은 쪽과 겹칩니다."""
    queue = _Queue(DueNoteDto(new_tsid(), 8, 100, relation_settled_batches=8))
    threads = _Hanging()
    tick = asyncio.create_task(LiveLinkService(queue, threads, POLICY).tick())
    await threads.started.wait()
    tick.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tick
    assert (queue.released, queue.extended) == (0, [POLICY.cancel_grace_seconds])
