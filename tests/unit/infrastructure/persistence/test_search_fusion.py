"""레인 둘을 합칠 때 무엇이 조용히 틀어지는가.

**합치는 쪽이 점수를 안 봅니다.** 순위만 씁니다. 그래서 한 레인이 다른 레인보다 점수
단위가 커도 결과가 안 기울고, 대신 **같은 조각을 같은 것으로 알아보는지**가 전부입니다.
못 알아보면 한 노트가 두 줄로 나와서 예산을 두 배로 먹습니다.
"""

import asyncio
from collections.abc import Sequence

import pytest

from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.persistence.search import FusedTranscriptReader

SCOPE = NoteScopeVo("0WS00000001", ("0NOTE00000001", "0NOTE00000002"))


class _Lane(TranscriptReader):
    def __init__(self, channel: RetrievalChannel, *hits: SearchHitVo) -> None:
        self._channel = channel
        self._hits = hits
        self.asked_limit: int | None = None

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        self.asked_limit = limit
        return [RetrievedHitDto(hit, frozenset({self._channel})) for hit in self._hits[:limit]]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset(hit.note_id for hit in self._hits if hit.note_id in note_ids)


def _hit(start_ms: int, text: str = "본문", note_id: str = "0NOTE00000001") -> SearchHitVo:
    return SearchHitVo(note_id=note_id, text=text, start_ms=start_ms)


def _fused(*lanes: TranscriptReader, k: int = 60) -> FusedTranscriptReader:
    return FusedTranscriptReader(lanes, k)


async def test_두_레인이_올린_같은_조각은_한_줄로_합쳐진다() -> None:
    same = _hit(1000)
    fused = _fused(
        _Lane(RetrievalChannel.VECTOR, same),
        _Lane(RetrievalChannel.TRIGRAM, same),
    )

    found = await fused.find_similar(SCOPE, "질의", 5)

    assert len(found) == 1


async def test_합쳐진_조각은_올린_레인을_둘_다_달고_나온다() -> None:
    """어느 축이 찾았는지가 지워지면 축을 늘린 효과를 사후에 못 잽니다."""
    same = _hit(1000)
    fused = _fused(
        _Lane(RetrievalChannel.VECTOR, same),
        _Lane(RetrievalChannel.TRIGRAM, same),
    )

    found = await fused.find_similar(SCOPE, "질의", 5)

    assert found[0].channels == {RetrievalChannel.VECTOR, RetrievalChannel.TRIGRAM}


async def test_두_레인이_올린_조각이_한_레인만_올린_것보다_앞선다() -> None:
    both = _hit(1000, "둘 다 찾은 말")
    one = _hit(2000, "한쪽만 찾은 말")
    fused = _fused(
        _Lane(RetrievalChannel.VECTOR, one, both),
        _Lane(RetrievalChannel.TRIGRAM, both),
    )

    found = await fused.find_similar(SCOPE, "질의", 5)

    assert found[0].hit == both


async def test_레인마다_예산을_레인_수만큼_넓혀_묻는다() -> None:
    """각 레인이 상위 5만 보면, 합친 뒤 상위 5는 겹치는 것만 남아 얇아집니다."""
    lane = _Lane(RetrievalChannel.VECTOR, _hit(1000))
    fused = _fused(lane, _Lane(RetrievalChannel.TRIGRAM))

    await fused.find_similar(SCOPE, "질의", 5)

    assert lane.asked_limit == 10


async def test_범위가_비면_레인을_아예_안_부른다() -> None:
    lane = _Lane(RetrievalChannel.VECTOR, _hit(1000))
    fused = _fused(lane)

    await fused.find_similar(NoteScopeVo.empty("0WS00000001"), "질의", 5)

    assert lane.asked_limit is None


def test_레인_없이는_만들_수_없다() -> None:
    with pytest.raises(ValueError, match="레인"):
        _fused()


class _Broken(TranscriptReader):
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        raise SearchUnavailableError("OperationalError")

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        raise SearchUnavailableError("OperationalError")


async def test_한_레인이_죽어도_나머지로_답한다() -> None:
    """**축을 늘린 것이 실패 확률을 늘리면 안 됩니다.** 레인 둘이면 죽을 자리도 둘입니다."""
    fused = _fused(_Lane(RetrievalChannel.VECTOR, _hit(1000)), _Broken())

    found = await fused.find_similar(SCOPE, "질의", 5)

    assert [hit.hit.start_ms for hit in found] == [1000]


async def test_전부_죽으면_검색_실패로_올린다() -> None:
    """살아남은 축이 없으면 빈 결과가 아니라 실패입니다. 빈 결과는 '못 찾았다'는 뜻입니다."""
    fused = _fused(_Broken(), _Broken())

    with pytest.raises(SearchUnavailableError):
        await fused.find_similar(SCOPE, "질의", 5)


@pytest.mark.parametrize("indexed", [False, True])
async def test_검색_축은_앞_축이_끝난_뒤_다음_축을_읽는다(indexed: bool) -> None:
    events: list[str] = []

    class Yielding(_Lane):
        async def find_similar(
            self, scope: NoteScopeVo, query: str, limit: int
        ) -> list[RetrievedHitDto]:
            events.append(f"start-{self._channel}")
            await asyncio.sleep(0)
            events.append(f"end-{self._channel}")
            return await super().find_similar(scope, query, limit)

        async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
            await self.find_similar(SCOPE, "색인 여부", 1)
            return await super().find_indexed_notes(note_ids)

    fused = _fused(Yielding(RetrievalChannel.VECTOR), Yielding(RetrievalChannel.TRIGRAM))
    if indexed:
        await fused.find_indexed_notes(SCOPE.note_ids)
    else:
        await fused.find_similar(SCOPE, "질의", 5)

    assert events == [
        f"start-{RetrievalChannel.VECTOR}",
        f"end-{RetrievalChannel.VECTOR}",
        f"start-{RetrievalChannel.TRIGRAM}",
        f"end-{RetrievalChannel.TRIGRAM}",
    ]
