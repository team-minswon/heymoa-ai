"""가짜를 끼운 조립. `container()`와 같은 것을 엮되 바깥으로 나가는 것만 대역으로 바꿉니다.

**프로덕션 `container`에 갈아끼우기 인자를 두지 않으려고 여기 있습니다.** 대역은 테스트가
갖는 것이 맞습니다. 대신 배선이 갈라질 수 있으니, 여기서 만드는 것은 `container`가 만드는
것과 같은 타입이어야 합니다. 대조하던 검사는 v005에서 걷었으니 손으로 맞춥니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.infrastructure.agent.chatbot.runner import build_chat_runner
from heymoa.infrastructure.container.workers import WorkerSupervisor
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.database.engine import create_engine as create_sync_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.prompts.prompt_version_dao import PromptVersionDao
from heymoa.infrastructure.persistence.search import (
    DIMENSIONS,
    ProposalSearchDao,
    TranscriptVectorDao,
)
from heymoa.infrastructure.persistence.valkey.turn_heartbeat import ValkeyTurnHeartbeat
from heymoa.infrastructure.persistence.valkey.turn_lock import ValkeyTurnLock
from heymoa.infrastructure.persistence.valkey.turn_stream import ValkeyTurnStream
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.policies.retrieval import TRANSCRIPT_SEARCH
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.presentation.app import create_app
from heymoa.presentation.app_state import AppState
from heymoa.presentation.internal_auth import InternalAuth
from heymoa.presentation.schemas.events import entry_of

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
        watch_progress: bool = False,
    ) -> Any:
        del spec, max_retries, output_token_limit, watch_progress
        return self._model


@asynccontextmanager
async def assembled(
    database_url: str,
    *,
    model: Any,
    embeddings: Any = None,
    server: httpx.AsyncBaseTransport | None = None,
    external: httpx.AsyncBaseTransport | None = None,
    valkey_url: str = "",
) -> AsyncGenerator[AppState]:
    """`container()`가 엮는 것을 같은 순서로 엮습니다. 밖으로 나가는 셋만 대역입니다.

    턴 스트림은 대역이 아닙니다 — server 가 읽는 모양이 계약이라 실제 Valkey 에 씁니다.
    """
    database = TransactionRunner(create_sync_engine(database_url), OtelTransactionMetrics())
    stream = valkey.Redis.from_url(valkey_url, decode_responses=True)
    client = httpx.AsyncClient(
        base_url=SERVER_ORIGIN,
        transport=server,
        headers={INTERNAL_TOKEN_HEADER: TOKEN},
    )
    try:
        checkpointer = PgCheckpointSaver(database)
        yield _services(
            database,
            stream,
            client,
            checkpointer,
            model,
            embeddings,
            external,
            TurnRunService(
                ValkeyTurnStream(stream, ttl_seconds=600, maxlen=20_000),
                entry_of,
                turn_timeout_seconds=60.0,
                heartbeat=ValkeyTurnHeartbeat(stream, load_policies().turn_lock.heartbeat),
            ),
        )
    finally:
        await stream.aclose()
        await client.aclose()
        database.engine.dispose()


def _services(
    database: TransactionRunner,
    stream: valkey.Redis,
    client: httpx.AsyncClient,
    checkpointer: BaseCheckpointSaver[str],
    model: Any,
    embeddings: Any,
    external: httpx.AsyncBaseTransport | None,
    turns: TurnRunService,
) -> AppState:
    models = _FixedRegistry(model)
    prompts = StaticPrompts(load_policies().prompt_fallbacks)
    vectors = embeddings or FakeEmbeddings()
    search = TranscriptVectorDao(database, vectors)
    proposals = ProposalSearchDao(database, vectors, TRANSCRIPT_SEARCH.trigram_threshold)
    runner = build_chat_runner(
        load_policies(),
        models,
        prompts,
        server=client,
        token=TOKEN,
        search=search,
        proposals=proposals,
        provider=external,
        external_writes=True,  # 도구 승인을 검증하는 통합 테스트라 바깥 쓰기를 엽니다
        checkpointer=checkpointer,
    )
    return AppState(
        chat=ChatMessageService(
            runner,
            ValkeyTurnLock(
                stream, load_policies().turn_lock, claim_fence=PgTurnFence(database).claim
            ),
        ),
        turns=turns,
        prompts=PromptVersionService(PromptVersionDao(database)),
        titles=None,  # type: ignore[arg-type]  # 채팅 턴만 보는 조립입니다
        internal_search=cast(Any, None),  # 도구 승인 통합 테스트라 검색 경로를 부르지 않습니다
        auth=InternalAuth(),
    )


def test_app(database_url: str, **overrides: Any) -> Any:
    """조립을 lifespan에 걸어 준 앱입니다. `TestClient`가 그 안에서 엽니다."""

    opened: list[AppState] = []

    @asynccontextmanager
    async def open_services() -> AsyncGenerator[None]:
        async with assembled(database_url, **overrides) as services:
            workers = WorkerSupervisor()
            workers.add_draining(services.turns, "chat-turns")
            async with workers.running():
                opened.append(services)
                yield

    return create_app((open_services,), lambda: opened[0])
