"""전사 임베딩 적재 — 실제 Postgres + pgvector.

**멱등성이 본론입니다.** 재분석은 같은 `note_id`로 다시 들어오는데, 지우고 넣지 않으면
회의 하나를 두 번 분석할 때마다 검색 결과가 두 배로 나옵니다.

임베딩 모델은 가짜입니다. 실제 OpenAI는 안 부릅니다 — 과금됩니다.
"""

import json
from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import (
    PgTranscriptIndex,
    TranscriptUnitRecord,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.assembly import FakeEmbeddings
from tests.factories.policies import POOL
from tests.integration.conftest import chat_app

EMBEDDING = load_policies().gateway.embedding
INDEXING = load_policies().indexing

NOTE_ID = "0NOTE00000001"
OTHER_NOTE = "0NOTE00000002"


@pytest.fixture
def embeddings_db(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
    engine.dispose()
    yield schema


@pytest.fixture
async def factory(embeddings_db: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(embeddings_db, POOL)
    yield create_session_factory(engine)
    await engine.dispose()


def _indexing(factory: async_sessionmaker[AsyncSession]) -> TranscriptIndexingService:
    """진짜 검색 구현에 가짜 벡터만 끼웁니다. 조각을 나누는 규칙은 도메인이 갖습니다."""
    store = PgTranscriptIndex(factory, FakeEmbeddings())
    return TranscriptIndexingService(
        store, TiktokenMeasure(EMBEDDING.model), INDEXING.max_chunk_size
    )


async def _count(factory: async_sessionmaker[AsyncSession], note_id: str) -> int:
    async with factory() as session:
        return (
            await session.scalar(
                select(func.count())
                .select_from(TranscriptUnitRecord)
                .where(TranscriptUnitRecord.note_id == note_id)
            )
            or 0
        )


def _transcript(count: int, prefix: str = "발화") -> Transcript:
    return Transcript(segments=_segments(count, prefix))


def _segments(count: int, prefix: str = "발화") -> tuple[TranscriptSegment, ...]:
    # 한 세그먼트가 약 120토큰이라 다섯이면 500을 넘어 청크가 갈립니다.
    return tuple(
        TranscriptSegment(
            segment_id=parse_tsid(f"01JSEG{i:07d}"),
            text=f"{prefix}{i}번입니다 " + "가나다라마바사아자차" * 10,
            start_ms=i * 1000,
            end_ms=i * 1000 + 900,
        )
        for i in range(count)
    )


async def test_분석이_끝나면_임베딩이_쌓인다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    index = _indexing(factory)

    chunks = await index.index_transcript(NOTE_ID, _transcript(8))

    assert chunks > 1, "여덟 세그먼트면 500토큰을 넘어 청크가 갈려야 합니다"
    assert await _count(factory, NOTE_ID) == chunks


async def test_분석이_만든_CHUNK에_임베딩_모델이_남는다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """모델을 바꾸는 날 어느 행을 다시 색인할지는 이 칸으로 가립니다."""
    index = _indexing(factory)

    chunks = await index.index_transcript(NOTE_ID, _transcript(8))

    async with factory() as session:
        with_model = await session.scalar(
            text(
                "SELECT count(*) FROM transcript_units"
                " WHERE note_id = :note_id AND embedding_model IS NOT NULL"
            ),
            {"note_id": NOTE_ID},
        )
    assert with_model == chunks


async def test_CHUNK도_되돌린_옛_앱이_읽는_칸을_채운다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    index = _indexing(factory)

    chunks = await index.index_transcript(NOTE_ID, _transcript(8))

    async with factory() as session:
        filled = await session.scalar(
            text(
                "SELECT count(*) FROM transcript_units WHERE note_id = :note_id"
                " AND cardinality(segment_ids) > 0 AND metadata ? 'start_ms'"
            ),
            {"note_id": NOTE_ID},
        )
    assert filled == chunks


async def test_같은_분석을_두_번_돌려도_행이_안_늘어난다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """재분석은 같은 `note_id`로 옵니다. 안 지우면 검색 결과가 두 배로 나옵니다."""
    index = _indexing(factory)

    first = await index.index_transcript(NOTE_ID, _transcript(8))
    await index.index_transcript(NOTE_ID, _transcript(8))

    assert await _count(factory, NOTE_ID) == first


async def test_재분석에서_전사가_줄면_옛_행이_사라진다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """지우고 넣기가 아니라 덮어쓰기였다면 여기서 옛 청크가 남습니다."""
    index = _indexing(factory)

    await index.index_transcript(NOTE_ID, _transcript(12))
    await index.index_transcript(NOTE_ID, _transcript(2))

    assert await _count(factory, NOTE_ID) == 1


async def test_다른_노트의_임베딩은_안_건드린다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """`note_id` 필터가 빠지면 한 노트 재분석이 워크스페이스 전체를 지웁니다."""
    index = _indexing(factory)
    await index.index_transcript(OTHER_NOTE, _transcript(4, prefix="남의발화"))
    before = await _count(factory, OTHER_NOTE)

    await index.index_transcript(NOTE_ID, _transcript(8))

    assert await _count(factory, OTHER_NOTE) == before


async def test_전사가_비면_행이_남지_않는다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    embeddings = FakeEmbeddings()
    store = PgTranscriptIndex(factory, embeddings)
    index = TranscriptIndexingService(
        store, TiktokenMeasure(EMBEDDING.model), INDEXING.max_chunk_size
    )
    await index.index_transcript(NOTE_ID, _transcript(8))

    assert await index.index_transcript(NOTE_ID, Transcript(segments=())) == 0
    assert await _count(factory, NOTE_ID) == 0
    # 청크가 없으면 임베딩 API를 아예 안 부릅니다. 빈 배치도 과금 대상입니다.
    assert len(embeddings.batches) == 1


async def test_청크_시각과_발화가_그대로_저장된다(
    factory: async_sessionmaker[AsyncSession], embeddings_db: str
) -> None:
    """검색 결과가 "언제 나온 얘기인가"를 답하는 값입니다."""
    index = _indexing(factory)
    await index.index_transcript(NOTE_ID, _transcript(8))

    engine = create_engine(embeddings_db)
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT u.start_ms, count(s.id)"
                " FROM transcript_units u"
                " JOIN transcript_unit_segments s ON s.unit_id = u.id"
                " WHERE u.note_id = :n GROUP BY u.id, u.start_ms ORDER BY u.id"
            ),
            {"n": NOTE_ID},
        ).fetchall()
    engine.dispose()

    assert rows[0][0] == 0
    assert rows[1][0] > 0
    assert all(r[1] > 0 for r in rows)


async def test_앱이_색인을_분석에_실제로_문다(embeddings_db: str, valkey_url: str) -> None:
    """**여기가 배선의 나머지 절반입니다.**

    `app.py`에서 `LangGraphAnalyzer(...)`의 `embedder` 인자를 지워도 다른 테스트는 전부
    초록입니다 — `embedder`가 optional이라 mypy도 못 잡습니다. 그래서 **analyzer를 안
    갈아끼우고** 실제 그래프를 태워 행이 쌓이는지 봅니다.
    """
    import httpx
    from httpx import ASGITransport, AsyncClient
    from langchain_core.messages import AIMessage

    from tests.doubles.models import StructuredChatModel

    callbacks: list[dict[str, object]] = []

    def server(request: httpx.Request) -> httpx.Response:
        callbacks.append(json.loads(request.content))
        return httpx.Response(204)

    engine = create_async_engine(embeddings_db, POOL)
    # analyzer는 안 갈아끼웁니다. 실제 그래프가 돌아야 배선이 검증됩니다.
    app = chat_app(
        embeddings_db,
        StructuredChatModel(messages=iter([AIMessage(content="요약입니다")] * 10)),
        valkey_url=valkey_url,
        embeddings=FakeEmbeddings(),
        callback=httpx.MockTransport(server),
    )

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
            response = await client.post(
                "/internal/v1/analyses",
                json={
                    "analysisId": "0K9GVJT2C4Q19",
                    "noteId": NOTE_ID,
                    "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q19",
                    "segments": [
                        {
                            "segmentId": str(s.segment_id),
                            "text": s.text,
                            "startMs": s.start_ms,
                            "endMs": s.end_ms,
                        }
                        for s in _segments(8)
                    ],
                },
            )
            assert response.status_code == 202
        # `BackgroundTasks`가 응답 뒤에 돕니다. 여기 오면 이미 끝났습니다.

    stored = await _count(create_session_factory(engine), NOTE_ID)
    await engine.dispose()

    assert stored > 1, "앱이 색인을 분석에 안 물렸습니다"
    assert callbacks and callbacks[0]["status"] == "SUCCEEDED"


async def test_같은_노트에_두_분석이_동시에_와도_최신이_남는다(embeddings_db: str) -> None:
    """**`analysis_id`가 다르면 큐의 중복 방지를 통과해 둘 다 돕니다.**

    잠금이 없으면 둘 다 `DELETE 0행`을 보고 같은 `(note_id, 0)`을 넣어 한쪽이 UNIQUE로
    롤백되는데, 진 쪽이 최신 전사였으면 DB에는 오래된 청크만 남습니다.
    advisory lock이 걸리면 나중 것이 앞의 것을 지우고 들어가 **마지막 승자가 온전히** 남습니다.
    """
    import asyncio

    engine = create_async_engine(embeddings_db, POOL)
    index = _indexing(create_session_factory(engine))

    await asyncio.gather(
        index.index_transcript(NOTE_ID, _transcript(12, prefix="옛날발화")),
        index.index_transcript(NOTE_ID, _transcript(4, prefix="최신발화")),
    )

    sync = create_engine(embeddings_db)
    with sync.begin() as conn:
        rows = conn.execute(
            text("SELECT text FROM transcript_units WHERE note_id = :n"), {"n": NOTE_ID}
        ).fetchall()
    sync.dispose()
    await engine.dispose()

    prefixes = {"옛날발화" in r[0] for r in rows}
    assert len(prefixes) == 1, f"두 분석의 청크가 섞였습니다: {rows}"
