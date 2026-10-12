from heymoa.application.dto.agendas import DueNoteDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import (
    AgendaSettleQueue,
    NoteAgendasError,
    NoteMeetingEndedError,
)
from heymoa.application.services.agendas.live_settle_service import LiveAgendaSettleService
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.infrastructure.policies.loading import load_policies

NOTE = DueNoteDto(new_tsid(), 16, 120)


class Queue(AgendaSettleQueue):
    def __init__(self, *, taken: bool = False) -> None:
        self.taken = taken
        self.marked: list[int] = []
        self.released = 0

    async def find_due_notes(self, every_batches: int, limit: int) -> tuple[DueNoteDto, ...]:
        return (NOTE,)

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return not self.taken

    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        self.released += 1

    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
        self.marked.append(batches)


class Flow(LiveAgendaSettlement):
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.runs = 0

    async def settle_note(self, note: DueNoteDto) -> NoteAgendasDto | None:
        self.runs += 1
        if self.error is not None:
            raise self.error
        return None


def _service(flow: Flow, queue: Queue) -> LiveAgendaSettleService:
    return LiveAgendaSettleService(flow, queue, load_policies().agendas)


async def test_settled_note_records_its_batches() -> None:
    queue = Queue()
    await _service(Flow(), queue).tick()
    assert queue.marked == [16]


async def test_failed_write_still_records_batches() -> None:
    queue = Queue()
    report = await _service(Flow(NoteAgendasError("down")), queue).tick()
    assert (report.failed, queue.marked) == (1, [16])


async def test_meeting_ended_is_not_a_failure() -> None:
    report = await _service(Flow(NoteMeetingEndedError()), Queue()).tick()
    assert (report.settled, report.failed) == (1, 0)


async def test_note_held_by_another_task_is_skipped() -> None:
    flow = Flow()
    await _service(flow, Queue(taken=True)).tick()
    assert flow.runs == 0


async def test_claim_is_released_after_failure() -> None:
    queue = Queue()
    await _service(Flow(NoteAgendasError("down")), queue).tick()
    assert queue.released == 1


async def test_unexpected_failure_does_not_stop_other_notes() -> None:
    other = DueNoteDto(new_tsid(), 8, 60)

    class TwoNotes(Queue):
        async def find_due_notes(self, every_batches: int, limit: int) -> tuple[DueNoteDto, ...]:
            return (NOTE, other)

    queue = TwoNotes()
    report = await _service(Flow(RuntimeError("snapshot")), queue).tick()
    assert (report.failed, queue.marked) == (2, [16, 8])


async def test_release_failure_does_not_stop_the_tick() -> None:
    class Broken(Queue):
        async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
            raise RuntimeError("db down")

    report = await _service(Flow(), Broken()).tick()
    assert report.settled == 1
