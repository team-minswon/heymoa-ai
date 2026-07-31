"""전사 임베딩 적재 — 실제 Postgres + pgvector.

**멱등성이 본론입니다.** 재분석은 같은 `note_id`로 다시 들어오는데, 지우고 넣지 않으면
회의 하나를 두 번 분석할 때마다 검색 결과가 두 배로 나옵니다.

임베딩 모델은 가짜입니다. 실제 OpenAI는 안 부릅니다 — 과금됩니다.
"""

import json
from collections.abc import AsyncIterator, Iterator

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa_ai.analysis.adapters.embedding import OpenAIEmbedder
from heymoa_ai.analysis.domain.entities import TranscriptSegment
from heymoa_ai.platform.config.settings import (
    DatabaseSettings,
    LlmSettings,
    RuntimeSettings,
    ServerSettings,
    Settings,
)
from heymoa_ai.platform.db.embeddings import DIMENSIONS, PgEmbeddingStore
from heymoa_ai.platform.db.engine import create_engine as create_async_engine
from heymoa_ai.platform.db.engine import create_session_factory
from tests.integration.conftest import compose_fake

NOTE_ID = "0NOTE00000001"
OTHER_NOTE = "0NOTE00000002"


class _FakeEmbeddings:
    """차원만 맞는 벡터를 돌려줍니다. 값은 안 봅니다 — 검색은 APP-108 몫입니다."""

    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(texts)
        return [[0.01 * (i + 1)] * DIMENSIONS for i in range(len(texts))]


@pytest.fixture
def embeddings_db(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_embeddings"))
    engine.dispose()
    yield schema


@pytest.fixture
async def factory(embeddings_db: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(DatabaseSettings(url=embeddings_db))
    yield create_session_factory(engine)
    await engine.dispose()


def _segments(count: int, prefix: str = "발화") -> tuple[TranscriptSegment, ...]:
    # 한 세그먼트가 약 120토큰이라 다섯이면 500을 넘어 청크가 갈립니다.
    return tuple(
        TranscriptSegment(
            text=f"{prefix}{i}번입니다 " + "가나다라마바사아자차" * 10,
            start_ms=i * 1000,
            end_ms=i * 1000 + 900,
        )
        for i in range(count)
    )


async def test_분석이_끝나면_임베딩이_쌓인다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PgEmbeddingStore(factory)

    chunks = await OpenAIEmbedder(_FakeEmbeddings(), store).embed(NOTE_ID, _segments(8))

    assert chunks > 1, "여덟 세그먼트면 500토큰을 넘어 청크가 갈려야 합니다"
    assert await store.count(NOTE_ID) == chunks


async def test_같은_분석을_두_번_돌려도_행이_안_늘어난다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """재분석은 같은 `note_id`로 옵니다. 안 지우면 검색 결과가 두 배로 나옵니다."""
    store = PgEmbeddingStore(factory)
    embedder = OpenAIEmbedder(_FakeEmbeddings(), store)

    first = await embedder.embed(NOTE_ID, _segments(8))
    await embedder.embed(NOTE_ID, _segments(8))

    assert await store.count(NOTE_ID) == first


async def test_재분석에서_전사가_줄면_옛_행이_사라진다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """지우고 넣기가 아니라 덮어쓰기였다면 여기서 옛 청크가 남습니다."""
    store = PgEmbeddingStore(factory)
    embedder = OpenAIEmbedder(_FakeEmbeddings(), store)

    await embedder.embed(NOTE_ID, _segments(12))
    await embedder.embed(NOTE_ID, _segments(2))

    assert await store.count(NOTE_ID) == 1


async def test_다른_노트의_임베딩은_안_건드린다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """`note_id` 필터가 빠지면 한 노트 재분석이 워크스페이스 전체를 지웁니다."""
    store = PgEmbeddingStore(factory)
    embedder = OpenAIEmbedder(_FakeEmbeddings(), store)
    await embedder.embed(OTHER_NOTE, _segments(4, prefix="남의발화"))
    before = await store.count(OTHER_NOTE)

    await embedder.embed(NOTE_ID, _segments(8))

    assert await store.count(OTHER_NOTE) == before


async def test_전사가_비면_행이_남지_않는다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PgEmbeddingStore(factory)
    embeddings = _FakeEmbeddings()
    embedder = OpenAIEmbedder(embeddings, store)
    await embedder.embed(NOTE_ID, _segments(8))

    assert await embedder.embed(NOTE_ID, ()) == 0
    assert await store.count(NOTE_ID) == 0
    # 청크가 없으면 임베딩 API를 아예 안 부릅니다. 빈 배치도 과금 대상입니다.
    assert len(embeddings.batches) == 1


async def test_청크_시각과_번호가_그대로_저장된다(
    factory: async_sessionmaker[AsyncSession], embeddings_db: str
) -> None:
    """검색 결과가 "언제 나온 얘기인가"를 답하는 값입니다."""
    store = PgEmbeddingStore(factory)
    await OpenAIEmbedder(_FakeEmbeddings(), store).embed(NOTE_ID, _segments(8))

    engine = create_engine(embeddings_db)
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT chunk_index, start_ms FROM transcript_embeddings "
                "WHERE note_id = :n ORDER BY chunk_index"
            ),
            {"n": NOTE_ID},
        ).fetchall()
    engine.dispose()

    assert [r[0] for r in rows] == list(range(len(rows)))
    assert rows[0][1] == 0
    assert rows[1][1] > 0


async def test_앱이_임베더를_그래프에_실제로_문다(embeddings_db: str) -> None:
    """**여기가 배선의 나머지 절반입니다.**

    `app.py`에서 `LangGraphAnalyzer(...)`의 `embedder` 인자를 지워도 다른 테스트는 전부
    초록입니다 — `embedder`가 optional이라 mypy도 못 잡습니다. 그래서 **analyzer를 안
    갈아끼우고** 실제 그래프를 태워 행이 쌓이는지 봅니다.
    """
    import httpx
    from httpx import ASGITransport, AsyncClient
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    from heymoa_ai.platform.bootstrap.app import create_app

    callbacks: list[dict[str, object]] = []

    def server(request: httpx.Request) -> httpx.Response:
        callbacks.append(json.loads(request.content))
        return httpx.Response(204)

    engine = create_async_engine(DatabaseSettings(url=embeddings_db))
    app = create_app(
        Settings(
            database=DatabaseSettings(url=embeddings_db),
            llm=LlmSettings(api_key=SecretStr("sk-test")),
            runtime=RuntimeSettings(analysis_workers=1),
            # callbackUrl origin과 같아야 202입니다
            server=ServerSettings(base_url="http://server"),
        ),
        build=compose_fake(
            # analyzer는 안 갈아끼웁니다. 실제 LangGraphAnalyzer가 돌아야 배선이 검증됩니다.
            chat_model=GenericFakeChatModel(messages=iter([AIMessage(content="요약입니다")] * 10)),
            embeddings=_FakeEmbeddings(),
            callback=httpx.MockTransport(server),
        ),
    )

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
            response = await client.post(
                "/internal/v1/analyses",
                json={
                    "analysisId": "0ANALYSIS0001",
                    "noteId": NOTE_ID,
                    "callbackUrl": "http://server/internal/v1/callbacks/analyses/0ANALYSIS0001",
                    "segments": [
                        {"text": s.text, "startMs": s.start_ms, "endMs": s.end_ms}
                        for s in _segments(8)
                    ],
                },
            )
            assert response.status_code == 202
        # lifespan 종료가 큐를 비웁니다 (`queue.stop()`이 `join`합니다).

    store = PgEmbeddingStore(create_session_factory(engine))
    stored = await store.count(NOTE_ID)
    await engine.dispose()

    assert stored > 1, "앱이 임베더를 그래프에 안 물렸습니다"
    assert callbacks and callbacks[0]["status"] == "SUCCEEDED"


async def test_같은_노트에_두_분석이_동시에_와도_최신이_남는다(embeddings_db: str) -> None:
    """**`analysis_id`가 다르면 큐의 중복 방지를 통과해 둘 다 돕니다.**

    잠금이 없으면 둘 다 `DELETE 0행`을 보고 같은 `(note_id, 0)`을 넣어 한쪽이 UNIQUE로
    롤백되는데, 진 쪽이 최신 전사였으면 DB에는 오래된 청크만 남습니다.
    advisory lock이 걸리면 나중 것이 앞의 것을 지우고 들어가 **마지막 승자가 온전히** 남습니다.
    """
    import asyncio

    engine = create_async_engine(DatabaseSettings(url=embeddings_db))
    store = PgEmbeddingStore(create_session_factory(engine))
    embedder = OpenAIEmbedder(_FakeEmbeddings(), store)

    await asyncio.gather(
        embedder.embed(NOTE_ID, _segments(12, prefix="옛날발화")),
        embedder.embed(NOTE_ID, _segments(4, prefix="최신발화")),
    )

    sync = create_engine(embeddings_db)
    with sync.begin() as conn:
        rows = conn.execute(
            text("SELECT text FROM transcript_embeddings WHERE note_id = :n"), {"n": NOTE_ID}
        ).fetchall()
    sync.dispose()
    await engine.dispose()

    prefixes = {"옛날발화" in r[0] for r in rows}
    assert len(prefixes) == 1, f"두 분석의 청크가 섞였습니다: {rows}"
