"""운영 조립의 검색 — 실제 Postgres + pgvector + pg_trgm.

배포 정책(`TRANSCRIPT_SEARCH`)의 두 레인을 `build_search` 가 RRF 로 합친 것과, 색인 유무 판정, 명제 검색을
실제 표로 봅니다.
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.container.adapters import build_proposal_search, build_search
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from tests.doubles.assembly import FakeEmbeddings
from tests.factories.policies import BUDGET, POOL

NOTE_ID = "0NOTE00000001"
EMBEDDED_ONLY_LATER = "0NOTE00000002"
EMPTY_NOTE = "0NOTE00000003"
SCOPE = NoteScope("0WS00000001", (NOTE_ID,))

_UNITS = (
    (NOTE_ID, "배포 파이프라인 롤백 절차를 다시 정합니다", 0, True),
    (NOTE_ID, "회의실 예약은 다음 주에 옮깁니다", 1000, True),
    (EMBEDDED_ONLY_LATER, "롤백 리허설은 금요일에 합니다", 0, False),
)
_PROPOSALS = (
    ("0K9GVJT2C4Q2A", NOTE_ID, "배포 롤백 절차를 문서로 남긴다"),
    ("0K9GVJT2C4Q2B", NOTE_ID, "회의실을 다음 주로 옮긴다"),
)


@pytest.fixture
def seeded(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
        conn.execute(text("TRUNCATE candidate_index CASCADE"))
        for note_id, body, start_ms, embedded in _UNITS:
            conn.execute(
                text(
                    "INSERT INTO transcript_units (note_id, kind, text, start_ms, embedding, metadata)"
                    " VALUES (:n, 'CHUNK', :t, :s, CAST(:e AS vector), '{}'::jsonb)"
                ),
                {
                    "n": note_id,
                    "t": body,
                    "s": start_ms,
                    "e": str([0.1] * 1536) if embedded else None,
                },
            )
        for candidate_id, note_id, content in _PROPOSALS:
            conn.execute(
                text(
                    "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content,"
                    " embedding, embedding_status, revision, kind, status, metadata)"
                    " VALUES (:c, :n, 1, :t, CAST(:e AS vector), 'EMBEDDED', 1, 'DECISION', 'OPEN',"
                    " '{}'::jsonb)"
                ),
                {"c": candidate_id, "n": note_id, "t": content, "e": str([0.1] * 1536)},
            )
    engine.dispose()
    yield schema


@pytest.fixture
async def engine(seeded: str) -> AsyncIterator[object]:
    engine = create_async_engine(seeded, POOL, BUDGET)
    yield engine
    await engine.dispose()


async def test_운영_조립은_두_레인을_합친다(engine: object) -> None:
    """표면 축이 「롤백」을 찾고 의미 축도 같은 조각을 올리면 그 조각에 두 레인이 다 달립니다."""
    search = build_search(engine, FakeEmbeddings())  # type: ignore[arg-type]

    found = await search.find_similar(SCOPE, "롤백", 5)

    assert found[0].channels == {RetrievalChannel.VECTOR, RetrievalChannel.TRIGRAM}


async def test_임베딩_전_회의도_표면_축으로_찾는다(engine: object) -> None:
    search = build_search(engine, FakeEmbeddings())  # type: ignore[arg-type]

    found = await search.find_similar(NoteScope("0WS00000001", (EMBEDDED_ONLY_LATER,)), "롤백", 5)

    assert [hit.hit.text for hit in found] == ["롤백 리허설은 금요일에 합니다"]


async def test_단위가_없는_회의는_색인되지_않은_것으로_본다(engine: object) -> None:
    search = build_search(engine, FakeEmbeddings())  # type: ignore[arg-type]

    indexed = await search.find_indexed_notes([NOTE_ID, EMBEDDED_ONLY_LATER, EMPTY_NOTE])

    assert indexed == {NOTE_ID, EMBEDDED_ONLY_LATER}


async def test_명제를_뜻과_표면으로_찾는다(engine: object) -> None:
    proposals = build_proposal_search(engine, FakeEmbeddings())  # type: ignore[arg-type]

    found = await proposals.find_proposals(SCOPE, "롤백 절차", 5)

    assert found[0].proposal_id == "0K9GVJT2C4Q2A"


async def test_명제_검색도_범위_밖_회의는_안_본다(engine: object) -> None:
    proposals = build_proposal_search(engine, FakeEmbeddings())  # type: ignore[arg-type]

    found = await proposals.find_proposals(NoteScope("0WS00000001", (EMPTY_NOTE,)), "롤백", 5)

    assert found == []
