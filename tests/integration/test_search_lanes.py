"""운영 조립의 검색 — 실제 Postgres + pgvector + pg_trgm.

배포 정책(`TRANSCRIPT_SEARCH`)의 두 레인을 `build_search` 가 RRF 로 합친 것과, 색인 유무 판정, 명제 검색을
실제 표로 봅니다.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text

from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.container.adapters import build_proposal_search, build_search
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search import TranscriptVectorDao
from heymoa.infrastructure.persistence.search.proposal_search_dao import ProposalSearchDao
from tests.doubles.assembly import FakeEmbeddings
from tests.doubles.database import database_for, registry_for

NOTE_ID = "0NOTE00000001"
EMBEDDED_ONLY_LATER = "0NOTE00000002"
EMPTY_NOTE = "0NOTE00000003"
SCOPE = NoteScopeVo("0WS00000001", (NOTE_ID,))

_UNITS = (
    (NOTE_ID, "배포 파이프라인 롤백 절차를 다시 정합니다", 0, True),
    (NOTE_ID, "회의실 예약은 다음 주에 옮깁니다", 1000, True),
    (EMBEDDED_ONLY_LATER, "롤백 리허설은 금요일에 합니다", 0, False),
)
_PROPOSALS = (
    ("0K9GVJT2C4Q2A", NOTE_ID, "배포 롤백 절차를 문서로 남긴다", 7),
    ("0K9GVJT2C4Q2B", NOTE_ID, "회의실을 다음 주로 옮긴다", 4),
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
        for candidate_id, note_id, content, revision in _PROPOSALS:
            conn.execute(
                text(
                    "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content,"
                    " embedding, embedding_status, revision, kind, status, metadata)"
                    " VALUES (:c, :n, 1, :t, CAST(:e AS vector), 'EMBEDDED', :r, 'DECISION', 'OPEN',"
                    " '{}'::jsonb)"
                ),
                {
                    "c": candidate_id,
                    "n": note_id,
                    "t": content,
                    "r": revision,
                    "e": str([0.1] * 1536),
                },
            )
    engine.dispose()
    yield schema


@pytest.fixture
def database(seeded: str) -> Iterator[TransactionRunner]:
    made = database_for(seeded)
    yield made
    made.engine.dispose()


async def test_운영_조립은_두_레인을_합친다(database: TransactionRunner) -> None:
    """표면 축이 「롤백」을 찾고 의미 축도 같은 조각을 올리면 그 조각에 두 레인이 다 달립니다."""
    search = build_search(registry_for(database, FakeEmbeddings()))

    found = await search.find_similar(SCOPE, "롤백", 5)

    assert found[0].channels == {RetrievalChannel.VECTOR, RetrievalChannel.TRIGRAM}


async def test_임베딩_전_회의도_표면_축으로_찾는다(database: TransactionRunner) -> None:
    search = build_search(registry_for(database, FakeEmbeddings()))

    found = await search.find_similar(NoteScopeVo("0WS00000001", (EMBEDDED_ONLY_LATER,)), "롤백", 5)

    assert [hit.hit.text for hit in found] == ["롤백 리허설은 금요일에 합니다"]


async def test_단위가_없는_회의는_색인되지_않은_것으로_본다(database: TransactionRunner) -> None:
    search = build_search(registry_for(database, FakeEmbeddings()))

    indexed = await search.find_indexed_notes([NOTE_ID, EMBEDDED_ONLY_LATER, EMPTY_NOTE])

    assert indexed == {NOTE_ID, EMBEDDED_ONLY_LATER}


async def test_명제를_뜻과_표면으로_찾는다(database: TransactionRunner) -> None:
    proposals = build_proposal_search(registry_for(database, FakeEmbeddings()))

    found = await proposals.find_similar(SCOPE, "롤백 절차", 5)

    assert (found[0].proposal_id, found[0].revision) == ("0K9GVJT2C4Q2A", 7)


@pytest.mark.parametrize("channel", ["meaning", "surface"])
async def test_두_검색_축이_기존_색인의_실제_판을_함께_읽는다(
    database: TransactionRunner, channel: str
) -> None:
    proposals = build_proposal_search(registry_for(database, FakeEmbeddings()))
    assert isinstance(proposals, ProposalSearchDao)
    found = (
        await proposals._by_meaning(SCOPE, "롤백 절차", 5)
        if channel == "meaning"
        else await proposals._by_surface(SCOPE.note_ids, "배포 롤백 절차를 문서로 남긴다", 5)
    )
    assert (found[0].proposal_id, found[0].revision) == ("0K9GVJT2C4Q2A", 7)


async def test_명제_검색도_범위_밖_회의는_안_본다(database: TransactionRunner) -> None:
    proposals = build_proposal_search(registry_for(database, FakeEmbeddings()))

    found = await proposals.find_similar(NoteScopeVo("0WS00000001", (EMPTY_NOTE,)), "롤백", 5)

    assert found == []


async def test_벡터_축은_거리_연산자를_맨_칸에_걸어_HNSW_를_탈_수_있습니다(
    database: TransactionRunner,
) -> None:
    """정렬 식이 캐스트나 함수로 감싸이면 결과는 같고 운영에서만 HNSW 대신 전수 계산이 됩니다.

    실제로 나간 SQL 을 그대로 EXPLAIN 합니다. 어느 계획을 고를지는 행 수에 달려 작은 시험
    표에서는 모양만 고정합니다."""
    sent: list[tuple[str, Any]] = []

    def capture(*args: Any) -> None:
        if "<=>" in args[2]:
            sent.append((args[2], args[3]))

    event.listen(database.engine, "before_cursor_execute", capture)
    try:
        await (
            registry_for(database, FakeEmbeddings())
            .get(TranscriptVectorDao)
            .find_similar(SCOPE, "롤백", 5)
        )
    finally:
        event.remove(database.engine, "before_cursor_execute", capture)
    [(statement, parameters)] = sent
    with database.engine.begin() as conn:
        plan = "\n".join(row[0] for row in conn.exec_driver_sql(f"EXPLAIN {statement}", parameters))

    assert "(embedding <=> " in plan
