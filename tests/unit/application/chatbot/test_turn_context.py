"""턴 하나짜리 조회 창구가 같은 회의의 명제를 두 번 읽지 않고, 턴의 읽기 동시 상한을 지키는가."""

import asyncio
from dataclasses import replace
from typing import Literal

import pytest

from heymoa.application.dto.notes import NoteSnapshotDto, SpokenLineDto
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.application.services.chat.turn_context import TurnScopedContext, TurnScopedContexts
from heymoa.domain.exceptions import ContextUnavailableError
from tests.doubles.ports import Sources
from tests.factories.chat import turn
from tests.factories.notes import snapshot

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


async def _auxiliary(scoped: ContextSource, kind: str) -> object:
    if kind == "speakers":
        return await scoped.read_unnamed_speaker_count(NOTE, turn())
    return await scoped.read_recent_lines(NOTE, turn(), 2)


@pytest.mark.parametrize("kind", ["speakers", "recent"])
@pytest.mark.parametrize("failed", [False, True])
async def test_보조_조회는_실패도_같은_턴에_재사용하고_다음_턴에_다시_읽는다(
    kind: str, failed: bool
) -> None:
    note = replace(snapshot(NOTE), lines=(SpokenLineDto("처음", 0, speaker_assigned=False),))
    source = Sources(note=note, breaks=failed)
    contexts = TurnScopedContexts(source)

    async with contexts.session(asyncio.Semaphore(1)) as scoped:
        for _ in range(2):
            if failed:
                with pytest.raises(ContextUnavailableError):
                    await _auxiliary(scoped, kind)
            else:
                await _auxiliary(scoped, kind)
        source.breaks = False
        # 턴 중 원본이 회복되어도 실패한 읽기를 자동 재시도하지 않습니다.
        if failed:
            with pytest.raises(ContextUnavailableError):
                await _auxiliary(scoped, kind)
    async with contexts.session(asyncio.Semaphore(1)) as fresh:
        value = await _auxiliary(fresh, kind)

    assert (source.asked, value) == (
        [f"{kind}:{NOTE}", f"{kind}:{NOTE}"],
        1 if kind == "speakers" else note.lines,
    )


async def test_최근_발언의_서로_다른_한도는_결과를_섞지_않는다() -> None:
    lines = (SpokenLineDto("첫째", 0), SpokenLineDto("둘째", 1000))
    source = Sources(note=replace(snapshot(NOTE), lines=lines))
    async with TurnScopedContexts(source).session(asyncio.Semaphore(1)) as scoped:
        one = await scoped.read_recent_lines(NOTE, turn(), 1)
        two = await scoped.read_recent_lines(NOTE, turn(), 2)
        again = await scoped.read_recent_lines(NOTE, turn(), 1)

    assert (one, two, again, source.asked) == (
        lines[-1:],
        lines,
        lines[-1:],
        [f"recent:{NOTE}", f"recent:{NOTE}"],
    )


class _PendingAuxiliary(Sources):
    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.calls = 0

    async def _wait(self) -> None:
        self.calls += 1
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise

    async def read_unnamed_speaker_count(self, note_id: str, turn: object) -> int:
        await self._wait()
        return 3

    async def read_recent_lines(
        self, note_id: str, turn: object, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        await self._wait()
        return (SpokenLineDto("확인", 0),)


@pytest.mark.parametrize("kind", ["speakers", "recent"])
@pytest.mark.parametrize("finish", ["release", "close"])
async def test_대기자_취소는_공유_읽기를_살리고_턴_종료는_원본까지_정리한다(
    kind: str, finish: Literal["release", "close"]
) -> None:
    source = _PendingAuxiliary()
    scoped = TurnScopedContext(source, asyncio.Semaphore(1))
    first = asyncio.create_task(_auxiliary(scoped, kind))
    second = asyncio.create_task(_auxiliary(scoped, kind))
    try:
        async with asyncio.timeout(3):
            await source.entered.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            if finish == "close":
                await scoped.aclose()
                with pytest.raises(asyncio.CancelledError):
                    await second
            else:
                source.release.set()
                value = await second
                assert value == (3 if kind == "speakers" else (SpokenLineDto("확인", 0),))
    finally:
        source.release.set()
        await scoped.aclose()
        await asyncio.gather(first, second, return_exceptions=True)

    assert (source.calls, source.cancelled.is_set()) == (1, finish == "close")
