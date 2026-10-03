"""턴 하나짜리 조회 창구가 같은 회의의 명제를 두 번 읽지 않고, 턴의 읽기 동시 상한을 지키는가."""

import asyncio

from heymoa.application.dto.notes import NoteSnapshotDto
from heymoa.application.services.chat.turn_context import TurnScopedContext
from tests.doubles.ports import Sources

NOTE = "0NOTE00000001"


async def test_같은_회의의_명제는_한_턴에_한_번만_읽는다() -> None:
    source = Sources()
    scoped = TurnScopedContext(source, asyncio.Semaphore(4))

    await scoped.read_proposals(NOTE)
    await scoped.read_proposals(NOTE)

    assert source.asked == [f"proposals:{NOTE}"]


async def test_전사_구간은_감싼_창구에서_읽는다() -> None:
    source = Sources()

    await TurnScopedContext(source, asyncio.Semaphore(4)).read_lines(NOTE, first=3, last=5)

    assert source.asked == [f"lines:{NOTE}:3-5"]


class _Slow(Sources):
    """노트 읽기가 한꺼번에 몇 개 돌았는지 셉니다."""

    def __init__(self) -> None:
        super().__init__()
        self.running = 0
        self.widest = 0

    async def note(self, note_id: str) -> NoteSnapshotDto:
        self.running += 1
        self.widest = max(self.widest, self.running)
        await asyncio.sleep(0.01)
        self.running -= 1
        raise LookupError(note_id)


async def test_한_턴의_읽기는_상한만큼만_함께_돈다() -> None:
    source = _Slow()
    scoped = TurnScopedContext(source, asyncio.Semaphore(2))

    await asyncio.gather(*(scoped.note(f"N{at}") for at in range(5)), return_exceptions=True)

    assert source.widest == 2
