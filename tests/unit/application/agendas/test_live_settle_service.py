import asyncio

import pytest
from pydantic import ValidationError

from heymoa.application.dto.agendas import DueNoteDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.agendas import (
    LinkQueue,
    NoteAgendasError,
    NoteAgendasRejectedError,
    NoteMeetingEndedError,
)
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.live_settle_service import LiveAgendaSettleService
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.infrastructure.policies.loading import load_policies

NOTE = DueNoteDto(new_tsid(), 16, 120)


class Queue(LinkQueue):
    def __init__(self, *, taken: bool = False) -> None:
        self.taken = taken
        self.marked: list[int] = []
        self.released = 0

    async def find_due_notes(
        self, agenda_every: int, relation_every: int, limit: int
    ) -> tuple[DueNoteDto, ...]:
        return (NOTE,)

    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return not self.taken

    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None:
        self.released += 1

    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
        self.marked.append(batches)

    async def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        return not self.taken

    async def mark_relation_batches(self, note_id: Tsid, batches: int) -> None: ...

    async def mark_closed(self, note_id: Tsid) -> None: ...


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


async def test_rejected_write_still_records_batches() -> None:
    """다시 해도 같은 거절이라, 남기지 않으면 tick 마다 같은 확정 호출을 다시 냅니다."""
    queue = Queue()
    report = await _service(Flow(NoteAgendasRejectedError("bad")), queue).tick()
    assert (report.failures, queue.marked) == (("NoteAgendasRejectedError",), [16])


async def test_transient_server_failure_keeps_batches_for_retry() -> None:
    """묶음 수를 남기면 새 묶음이 쌓이기 전까지 그 회의를 다시 집지 않아 확정을 잃습니다."""
    queue = Queue()
    await _service(Flow(NoteAgendasError("down")), queue).tick()
    assert queue.marked == []


async def test_transient_server_failure_holds_claim_until_lease_expires() -> None:
    """담당을 놓으면 장애 동안 5 초마다 확정 호출을 다시 냅니다."""
    queue = Queue()
    await _service(Flow(NoteAgendasError("down")), queue).tick()
    assert queue.released == 0


async def test_meeting_ended_is_not_a_failure() -> None:
    report = await _service(Flow(NoteMeetingEndedError()), Queue()).tick()
    assert (report.settled, report.failures) == (1, ())


async def test_note_held_by_another_task_is_skipped() -> None:
    flow = Flow()
    await _service(flow, Queue(taken=True)).tick()
    assert flow.runs == 0


async def test_claim_is_released_after_failure() -> None:
    queue = Queue()
    await _service(Flow(RuntimeError("bug")), queue).tick()
    assert queue.released == 1


async def test_unexpected_failure_does_not_stop_other_notes() -> None:
    other = DueNoteDto(new_tsid(), 8, 60)

    class TwoNotes(Queue):
        async def find_due_notes(
            self, agenda_every: int, relation_every: int, limit: int
        ) -> tuple[DueNoteDto, ...]:
            return (NOTE, other)

    queue = TwoNotes()
    report = await _service(Flow(RuntimeError("snapshot")), queue).tick()
    assert (len(report.failures), queue.marked) == (2, [16, 8])


async def test_release_failure_does_not_stop_the_tick() -> None:
    class Broken(Queue):
        async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
            raise RuntimeError("db down")

    report = await _service(Flow(), Broken()).tick()
    assert report.due == 1


async def test_notes_in_one_tick_settle_together() -> None:
    """한 회의의 확정이 끝나기를 기다리는 동안 다른 회의도 확정을 시작합니다."""
    other = DueNoteDto(new_tsid(), 8, 60)
    started: list[Tsid] = []
    both = asyncio.Event()

    class Waiting(Flow):
        async def settle_note(self, note: DueNoteDto) -> NoteAgendasDto | None:
            started.append(note.note_id)
            if len(started) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), timeout=1)
            return None

    class TwoNotes(Queue):
        async def find_due_notes(
            self, agenda_every: int, relation_every: int, limit: int
        ) -> tuple[DueNoteDto, ...]:
            return (NOTE, other)

    report = await _service(Waiting(), TwoNotes()).tick()
    assert report.settled == 2


def test_lease_not_beyond_worst_settle_is_rejected() -> None:
    """담당이 확정 도중에 풀리면 다른 태스크가 같은 회의를 다시 확정합니다."""
    policy = load_policies().agendas
    worst = policy.live.timeout_seconds * policy.empty_attempts
    with pytest.raises(ValidationError):
        AgendaSettlePolicy.model_validate({**policy.model_dump(), "lease_seconds": worst})


async def test_claim_failure_stays_with_its_note() -> None:
    """한 회의의 담당 잡기가 실패해도 같은 tick 의 다른 회의는 확정하고 결과에 남습니다."""
    other = DueNoteDto(new_tsid(), 8, 60)

    class OneBroken(Queue):
        async def find_due_notes(
            self, agenda_every: int, relation_every: int, limit: int
        ) -> tuple[DueNoteDto, ...]:
            return (NOTE, other)

        async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
            if note_id == NOTE.note_id:
                raise ConnectionError("db")
            return True

    report = await _service(Flow(), OneBroken()).tick()
    assert (report.settled, report.failures) == (1, ("ConnectionError",))


async def test_marking_failure_is_reported_not_settled() -> None:
    """묶음 수를 못 남기면 같은 묶음을 다시 확정하므로 성공으로 세지 않습니다."""

    class Broken(Queue):
        async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
            raise ConnectionError("db down")

    report = await _service(Flow(), Broken()).tick()
    assert (report.settled, report.failures) == (0, ("ConnectionError",))
