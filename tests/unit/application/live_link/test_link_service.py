from heymoa.application.dto.agendas import DueNoteDto, LinkRunDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import LinkQueue, LinkThreads, NoteAgendasError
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

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return True

    async def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return True

    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        self.released += 1

    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None: ...

    async def mark_relation_batches(self, note_id: Tsid, batches: int) -> None: ...

    async def find_due_notes(
        self, agenda_every: int, relation_every: int, limit: int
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
