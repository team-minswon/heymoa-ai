"""실물 색인이 케이스 회의록을 어떤 id 로 넣고, 검색 결과를 케이스의 id 로 되돌리는지입니다.

DB 와 임베딩이 붙는 경로는 `tests/integration/benchmarks/test_indexed_search.py` 가 봅니다.
"""

from collections.abc import Sequence
from typing import Any

from benchmarks.chat.cases import ChatCase, build_case
from benchmarks.chat.runtime.indexed_search import (
    CaseIndex,
    IndexShape,
    index_fingerprint,
    search_label,
    stored_note_ids,
)
from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy
from heymoa.domain.entities.transcript import Transcript
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo

_NOTE = "0NOTE0000001"
_SHAPE = IndexShape(
    embedding_model="openai/text-embedding-3-small", max_chunk_size=500, line_interval_ms=1000
)


def _case(lines: Sequence[str] = ("하나: 환불 한도는 50만 원입니다.",), **raw: Any) -> ChatCase:
    bodies = {_NOTE: {"title": "결제 회의", "transcript": list(lines)}}
    base = {"name": "c", "why": "w", "profile": "workspace", "turns": [], "note_bodies": bodies}
    return build_case(base | raw)


class _Indexer:
    def __init__(self) -> None:
        self.indexed: dict[str, Transcript] = {}

    async def index_transcript(self, note_id: str, transcript: Transcript) -> int:
        self.indexed[note_id] = transcript
        return len(transcript.segments)


class _Echo(TranscriptReader):
    """받은 범위의 회의록마다 한 줄씩 돌려줍니다. 무엇으로 물었는지 남깁니다."""

    def __init__(self) -> None:
        self.scopes: list[NoteScopeVo] = []

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        self.scopes.append(scope)
        channels = frozenset({RetrievalChannel.VECTOR})
        return [RetrievedHitDto(SearchHitVo(note, query, 0), channels) for note in scope.note_ids]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset(note_ids)


def _index(
    indexer: _Indexer, search: TranscriptReader, present: frozenset[str] = frozenset()
) -> CaseIndex:
    async def is_indexed(note_id: str) -> bool:
        return note_id in present

    return CaseIndex(indexer, search, _SHAPE, is_indexed)


def test_색인_id_는_회의록_id_칸에_들어가는_13자다() -> None:
    assert len(stored_note_ids(_case(), _SHAPE)[_NOTE]) == 13


def test_본문이_다르면_같은_회의록이라도_색인_id_가_다르다() -> None:
    first = stored_note_ids(_case(["가"]), _SHAPE)[_NOTE]
    assert first != stored_note_ids(_case(["나"]), _SHAPE)[_NOTE]


def test_임베딩_모델이_다르면_색인_id_가_다르다() -> None:
    other = IndexShape("openai/text-embedding-3-large", 500, 1000)
    assert stored_note_ids(_case(), _SHAPE) != stored_note_ids(_case(), other)


def test_색인_지문은_케이스_순서와_무관하다() -> None:
    cases = [_case(["가"]), _case(["나"])]
    assert index_fingerprint(cases, _SHAPE) == index_fingerprint(cases[::-1], _SHAPE)


async def test_케이스_회의록을_색인_id_로_넣는다() -> None:
    indexer = _Indexer()
    await _index(indexer, _Echo()).search_for(_case())
    assert list(indexer.indexed) == [stored_note_ids(_case(), _SHAPE)[_NOTE]]


async def test_심은_검색_결과도_그_회의록의_전사로_넣는다() -> None:
    planted = {"noteId": _NOTE, "text": "심은 줄", "startMs": 5}
    case = _case(search_hits=[planted])
    indexer = _Indexer()
    await _index(indexer, _Echo()).search_for(case)
    texts = [
        segment.text for segment in indexer.indexed[stored_note_ids(case, _SHAPE)[_NOTE]].segments
    ]
    assert "심은 줄" in texts


async def test_이미_색인된_회의록은_다시_넣지_않는다() -> None:
    indexer = _Indexer()
    stored = frozenset(stored_note_ids(_case(), _SHAPE).values())
    await _index(indexer, _Echo(), present=stored).search_for(_case())
    assert indexer.indexed == {}


async def test_범위의_회의록을_색인_id_로_바꿔_묻는다() -> None:
    inner = _Echo()
    search = await _index(_Indexer(), inner).search_for(_case())
    await search.find_similar(NoteScopeVo("0WS", (_NOTE,)), "환불", 3)
    assert inner.scopes[0].note_ids == (stored_note_ids(_case(), _SHAPE)[_NOTE],)


async def test_검색_결과의_회의록은_케이스의_id_로_돌아온다() -> None:
    search = await _index(_Indexer(), _Echo()).search_for(_case())
    found = await search.find_similar(NoteScopeVo("0WS", (_NOTE,)), "환불", 3)
    assert [each.hit.note_id for each in found] == [_NOTE]


async def test_케이스에_없는_회의록은_색인_어디에도_안_닿는다() -> None:
    inner = _Echo()
    search = await _index(_Indexer(), inner).search_for(_case())
    assert await search.find_similar(NoteScopeVo("0WS", ("0NOTE0000009",)), "환불", 3) == []


def test_검색_방식_이름에_운영_레인이_실린다() -> None:
    policy = TranscriptSearchPolicy(lanes=(RetrievalChannel.VECTOR, RetrievalChannel.TRIGRAM))
    assert search_label(policy) == "real-index-v1:vector+trigram"
