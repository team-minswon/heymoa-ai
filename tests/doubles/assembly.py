"""가짜를 끼운 조립. `container()`와 같은 것을 엮되 바깥으로 나가는 것만 대역으로 바꿉니다.

**프로덕션 `container`에 갈아끼우기 인자를 두지 않으려고 여기 있습니다.** 대역은 테스트가
갖는 것이 맞습니다. 대신 배선이 갈라질 수 있으니, 여기서 만드는 것은 `container`가 만드는
것과 같은 타입이어야 합니다. 대조하던 검사는 v005에서 걷었으니 손으로 맞춥니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.application.services.turn_runs import TurnRuns
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.container.lanes import (
    build_analysis_running,
    build_meeting_analysis,
    build_project_analysis,
)
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive
from heymoa.infrastructure.persistence.checkpoints import (
    create_checkpoint_pool,
    create_checkpointer,
)
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from heymoa.infrastructure.persistence.search import (
    DIMENSIONS,
    PgTranscriptIndex,
    PgVectorSearch,
)
from heymoa.infrastructure.persistence.turn_stream import ValkeyTurnStream
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.presentation.app import create_app
from heymoa.presentation.schemas.events import entry_of
from heymoa.presentation.services import Services
from tests.factories.policies import POOL, RENDERING, transport

__all__ = [
    "SERVER_ORIGIN",
    "TOKEN",
    "FakeEmbeddings",
    "assembled",
    "test_app",
]


class FakeEmbeddings:
    """질문과 문서를 같은 규칙으로 벡터화합니다. 실제 임베딩 API는 과금됩니다.

    "결제"가 든 텍스트만 첫 차원을 1로 둬서 검색이 그것을 위로 올립니다.
    """

    model = "fake-embedding"

    def __init__(self) -> None:
        self.batches: list[list[str]] = []
        """부른 횟수를 봅니다. 빈 배치도 과금 대상이라 안 부르는 것이 규칙입니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(list(texts))
        return [self._vector(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        return [1.0 if "결제" in text else 0.0, 1.0, *([0.0] * (DIMENSIONS - 2))]


EMBEDDING = load_policies().gateway.embedding
INDEXING = load_policies().indexing
SERVER_ORIGIN = "http://server"
TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다


class _FixedRegistry(ModelRegistry):
    """무슨 역할이 물어도 같은 모델을 줍니다. 대본은 그 모델이 갖습니다."""

    def __init__(self, model: Any) -> None:
        super().__init__(
            "sk-test",
            "https://gateway.test/api/v1",
            timeout_seconds=120,
            providers=("test",),
        )
        self._model = model

    def chat_model(
        self,
        spec: Any,
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
    ) -> Any:
        del spec, max_retries, output_token_limit
        return self._model


@asynccontextmanager
async def assembled(
    database_url: str,
    *,
    model: Any,
    embeddings: Any = None,
    server: httpx.AsyncBaseTransport | None = None,
    callback: httpx.AsyncBaseTransport | None = None,
    external: httpx.AsyncBaseTransport | None = None,
    analyzer: Any = None,
    valkey_url: str = "",
) -> AsyncGenerator[Services]:
    """`container()`가 엮는 것을 같은 순서로 엮습니다. 밖으로 나가는 넷만 대역입니다.

    턴 스트림은 대역이 아닙니다 — server 가 읽는 모양이 계약이라 실제 Valkey 에 씁니다.
    """
    engine = create_engine(database_url, POOL)
    pool = create_checkpoint_pool(database_url, POOL)
    stream = valkey.Redis.from_url(valkey_url, decode_responses=True)
    client = httpx.AsyncClient(
        base_url=SERVER_ORIGIN,
        transport=server,
        headers={INTERNAL_TOKEN_HEADER: TOKEN},
    )
    notifier_client = httpx.AsyncClient(transport=callback)
    try:
        await pool.open(wait=True)
        checkpointer = create_checkpointer(pool)
        await checkpointer.setup()
        yield _services(
            engine,
            client,
            notifier_client,
            checkpointer,
            model,
            embeddings,
            external,
            analyzer,
            TurnRuns(ValkeyTurnStream(stream, ttl_seconds=600, maxlen=20_000), entry_of),
        )
    finally:
        await stream.aclose()
        await notifier_client.aclose()
        await client.aclose()
        await pool.close()
        await engine.dispose()


def _services(
    engine: Any,
    client: httpx.AsyncClient,
    notifier_client: httpx.AsyncClient,
    checkpointer: AsyncPostgresSaver,
    model: Any,
    embeddings: Any,
    external: httpx.AsyncBaseTransport | None,
    analyzer: Any,
    turns: TurnRuns,
) -> Services:
    models = _FixedRegistry(model)
    prompts = StaticPrompts(load_policies().prompt_fallbacks)
    sessions = create_session_factory(engine)
    vectors = embeddings or FakeEmbeddings()
    search = PgVectorSearch(sessions, vectors)
    store = PgTranscriptIndex(sessions, vectors)
    runner = LangGraphAgentRunner(
        load_policies().chat,
        models,
        prompts,
        default_catalog(RENDERING),
        ToolDeps(
            search=search,
            external=transport(external),
            knowledge=HttpProjectKnowledge(client, TOKEN),
            graph=GraphRetriever(
                HttpKnowledgeGraph(client, TOKEN), load_policies().knowledge_graph
            ),
        ),
        TurnScopedContexts(HttpContextSource(client, TOKEN)),
        checkpointer,
        list,
    )
    indexing = TranscriptIndexingService(
        store, TiktokenMeasure(EMBEDDING.model), INDEXING.max_chunk_size
    )
    analysis_running = build_analysis_running(
        engine, load_policies().database, capacity=POOL.capacity
    )
    return Services(
        analyze=TranscriptAnalysisService(
            analyzer or LangGraphAnalyzer(load_policies().analysis, models, prompts),
            PgAnalysisArchive(create_session_factory(engine)),
            HttpAnalysisNotifier(notifier_client),
            indexing,
            PgSingleFlight(engine),
            INDEXING.timeout_seconds,
        ),
        meeting_analysis=build_meeting_analysis(
            load_policies(), engine, notifier_client, models, prompts, list, analysis_running
        ),
        project_analysis=build_project_analysis(
            load_policies(), engine, notifier_client, models, prompts, list, analysis_running
        ),
        chat=ChatMessageService(runner, PgTurnLock(engine)),
        callback_origins=TrustedOrigins.of((SERVER_ORIGIN,), TOKEN),
        turns=turns,
    )


def test_app(database_url: str, **overrides: Any) -> Any:
    """조립을 lifespan에 걸어 준 앱입니다. `TestClient`가 그 안에서 엽니다."""

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[Services]:
        async with assembled(database_url, **overrides) as services:
            yield services

    return create_app(open_services)
