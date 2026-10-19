"""실제 검색 조립에서 축 실패·취소와 요청 사이의 실행 경계를 확인합니다."""

import asyncio
from collections.abc import Callable, Coroutine, Sequence
from typing import Any

import pytest

from heymoa.application.interfaces.proposal_search import FoundProposalDto
from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.persistence.search.fused_transcript_reader import FusedTranscriptReader
from heymoa.infrastructure.persistence.search.proposal_search_dao import ProposalSearchDao

NOTE = "0NOTE00000001"
SCOPE = NoteScopeVo("0WS00000001", (NOTE,))
PATHS = ["transcript", "indexed-notes", "proposal"]


class _Axis:
    def __init__(
        self,
        name: str,
        events: list[str],
        *,
        empty: bool = False,
        error: BaseException | None = None,
        release: asyncio.Event | None = None,
    ) -> None:
        self.name, self.events = name, events
        self.empty, self.error, self.release = empty, error, release
        self.started = asyncio.Event()
        self.calls = 0

    async def read(self) -> bool:
        self.calls += 1
        self.events.append(f"start-{self.name}")
        self.started.set()
        if self.release is not None and self.calls == 1:
            await self.release.wait()
        await asyncio.sleep(0)
        self.events.append(f"end-{self.name}")
        if self.error is not None:
            raise self.error
        return not self.empty


class _Lane(TranscriptReader):
    def __init__(self, axis: _Axis) -> None:
        self.axis = axis

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        hit = SearchHitVo(NOTE, "공통 근거", 1000)
        return (
            [RetrievedHitDto(hit, frozenset({RetrievalChannel.VECTOR}))]
            if await self.axis.read()
            else []
        )

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset({NOTE}) if await self.axis.read() else frozenset()


class _Dao(ProposalSearchDao):
    """SQL 왕복 경계만 제어하며 검색의 순서·오류 격리·RRF는 실제 메서드를 실행합니다."""

    def __init__(self, meaning: _Axis, surface: _Axis) -> None:
        self.meaning, self.surface = meaning, surface

    async def _by_meaning(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        return [FoundProposalDto(NOTE, "0PROP00000001", 2)] if await self.meaning.read() else []

    async def _by_surface(
        self, note_ids: Sequence[str], query: str, limit: int
    ) -> list[FoundProposalDto]:
        return [FoundProposalDto(NOTE, "0PROP00000001", 2)] if await self.surface.read() else []


def _reader(path: str, first: _Axis, second: _Axis) -> Callable[[], Coroutine[Any, Any, Any]]:
    if path == "proposal":
        dao = _Dao(first, second)
        return lambda: dao.find_similar(SCOPE, "질의", 5)
    fused = FusedTranscriptReader([_Lane(first), _Lane(second)], 60)
    if path == "indexed-notes":
        return lambda: fused.find_indexed_notes(SCOPE.note_ids)
    return lambda: fused.find_similar(SCOPE, "질의", 5)


async def test_명제_DAO도_의미축이_끝난_뒤_표면축을_읽는다() -> None:
    events: list[str] = []
    found = await _reader("proposal", _Axis("meaning", events), _Axis("surface", events))()
    assert (events, found) == (
        ["start-meaning", "end-meaning", "start-surface", "end-surface"],
        [FoundProposalDto(NOTE, "0PROP00000001", 2)],
    )


@pytest.mark.parametrize("path", PATHS)
async def test_예상된_축_실패_뒤_성공한_영건은_전체_검색_실패가_아니다(path: str) -> None:
    events: list[str] = []
    read = _reader(
        path,
        _Axis("first", events, error=SearchUnavailableError("장애")),
        _Axis("second", events, empty=True),
    )
    result = await read()
    assert (result, events) == (
        frozenset() if path == "indexed-notes" else [],
        ["start-first", "end-first", "start-second", "end-second"],
    )


@pytest.mark.parametrize("path", ["indexed-notes", "proposal"])
async def test_모든_축이_실패하면_성공_영건으로_바꾸지_않는다(path: str) -> None:
    events: list[str] = []
    read = _reader(
        path,
        _Axis("first", events, error=SearchUnavailableError("첫 장애")),
        _Axis("second", events, error=SearchUnavailableError("둘째 장애")),
    )
    with pytest.raises(SearchUnavailableError):
        await read()
    assert events == ["start-first", "end-first", "start-second", "end-second"]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("cancelled", [False, True], ids=["unexpected", "cancelled"])
async def test_코드_오류나_취소_뒤에는_다음_축을_시작하지_않는다(
    path: str, cancelled: bool
) -> None:
    events: list[str] = []
    error = asyncio.CancelledError() if cancelled else TypeError("버그")
    read = _reader(path, _Axis("first", events, error=error), _Axis("second", events))
    with pytest.raises(type(error)) as caught:
        await read()
    assert (caught.value is error, events) == (True, ["start-first", "end-first"])


@pytest.mark.parametrize("path", PATHS)
async def test_한_요청이_축에서_대기해도_독립_요청은_같은_reader에서_진행한다(path: str) -> None:
    events: list[str] = []
    release = asyncio.Event()
    first = _Axis("first", events, release=release)
    read = _reader(path, first, _Axis("second", events))
    held = asyncio.create_task(read())
    try:
        await asyncio.wait_for(first.started.wait(), 1)
        completed = await asyncio.wait_for(read(), 1)
        still_waiting = not held.done()
    finally:
        release.set()
        await held
    assert (still_waiting, len(completed)) == (True, 1)
