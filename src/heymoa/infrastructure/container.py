"""조립 루트. **여기만 모든 구현을 압니다.**

지키는 것 둘입니다. **엮기만 하고 판단은 안 합니다** — 무엇을 고를지는 `.env`와 yml이
정합니다. **수명이 `container()` 하나입니다** — 여는 자리가 하나여야 닫는 자리도 하나고,
흩어지면 종료 때 새는 것이 생깁니다.

async인 이유는 `AsyncPostgresSaver`가 만들 때 실행 중인 루프를 요구해서입니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from langchain_openai import OpenAIEmbeddings
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.policies.retrieval import RetrievalChannel, RetrievalPolicy
from heymoa.application.services.approval import ApprovalService
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.vectors import VectorCache
from heymoa.infrastructure.approvals import InMemoryApprovalGate
from heymoa.infrastructure.config.policies import (
    load_analysis_policy,
    load_chat_policy,
    load_prompts,
)
from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
)
from heymoa.infrastructure.context import TurnScopedContexts
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    LangfusePrompts,
    ProductionPrompts,
    PromptSource,
    StaticPrompts,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive
from heymoa.infrastructure.persistence.checkpoints import (
    create_checkpoint_pool,
    create_checkpointer,
)
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live_context import PgLiveProgressRepository
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    FusedSearch,
    PgTranscriptIndex,
    PgTrigramSearch,
    PgVectorSearch,
)
from heymoa.infrastructure.server.auth import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.live_context import HttpLiveContext
from heymoa.infrastructure.server.live_context_payload import CanonicalApplyPayloadCodec
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker

__all__ = ["Container", "Settings", "container"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Settings:
    """영역별 설정을 한 덩어리로 나릅니다. 환경변수를 읽는 자리는 이 파일뿐입니다."""

    database: DatabaseSettings
    llm: LlmSettings
    server: ServerSettings
    runtime: RuntimeSettings
    observability: ObservabilitySettings

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database=DatabaseSettings(),
            llm=LlmSettings(),
            server=ServerSettings(),
            runtime=RuntimeSettings(),
            observability=ObservabilitySettings(),
        )


@dataclass(frozen=True, slots=True)
class Container:
    """presentation이 꺼내 쓰는 것입니다. **서비스뿐입니다.**

    자원(연결 풀·클라이언트)을 안 담습니다. 담으면 라우트가 그것을 꺼내 쓰기 시작하고
    수명이 다시 흩어집니다.
    """

    settings: Settings
    analyze: TranscriptAnalysisService
    chat: ChatMessageService
    approve: ApprovalService
    context_classifier: ContextClassifier
    callback_origins: TrustedOrigins
    """어느 주소로 알려도 되는지입니다. 라우트가 접수 단계에서 이것으로 거릅니다."""


@asynccontextmanager
async def container(settings: Settings | None = None) -> AsyncGenerator[Container]:
    """자원을 열고 서비스를 엮고, 나갈 때 역순으로 닫습니다.

    FastAPI `lifespan`이 이것을 씁니다. 테스트도 같은 자리를 씁니다.
    """
    resolved = settings or Settings.from_env()
    # 로그 설정은 여기서 하지 않습니다. 이 함수는 lifespan에서 열리는데 그때는 uvicorn이
    # 이미 기동 로그를 찍었습니다. 진입점이 import 시점에 겁니다 (`presentation/app.py`).
    engine = create_engine(resolved.database.url, echo=resolved.database.echo)
    pool = create_checkpoint_pool(resolved.database.url)
    server = _server_client(resolved.server)
    fallbacks = load_prompts()
    prompts = _prompts(resolved.observability, fallbacks)
    audit = _start_prompt_audit(resolved.observability, fallbacks)
    worker: asyncio.Task[None] | None = None
    try:
        await pool.open(wait=True)
        checkpointer = create_checkpointer(pool)
        # checkpoint 테이블을 만듭니다. 안 부르면 첫 채팅 요청에서 죽습니다.
        await checkpointer.setup()
        logger.info("조립을 마쳤습니다: db=%s", _host_of(resolved.database.url))
        tokenizer = TiktokenCodec()
        assembled = _assemble(resolved, engine, server, checkpointer, prompts, tokenizer)
        worker = _start_live_dispatch(
            resolved.runtime,
            lambda: _live_dispatch(
                resolved, engine, server, assembled.context_classifier, tokenizer
            ),
        )
        yield assembled
    finally:
        await _stop_background(worker, audit)
        # 안 보낸 trace를 밀어냅니다. 안 부르면 마지막 몇 실행이 Langfuse에 안 뜹니다.
        observability.flush()
        await server.aclose()
        await pool.close()
        await engine.dispose()


def _start_prompt_audit(
    settings: ObservabilitySettings,
    fallbacks: Mapping[str, str],
) -> asyncio.Task[None] | None:
    """Langfuse를 켠 환경에서만, 코드와 production이 갈렸는지 주기로 봅니다.

    요청 경로가 쓰는 원본을 여기에 넘기지 않습니다. 그쪽은 캐시와 fallback으로 답해서
    Langfuse가 죽어도 "같음"으로 보입니다.

    돌려준 task를 부르는 쪽이 붙잡고 있어야 합니다. 놓으면 GC가 도중에 거둡니다.
    """
    if not settings.tracing_enabled:
        return None
    return asyncio.create_task(drift.watch(ProductionPrompts(), fallbacks))


def _start_live_dispatch(
    settings: RuntimeSettings,
    factory: Callable[[], LiveDispatchWorker],
) -> asyncio.Task[None] | None:
    if not settings.live_context_enabled:
        return None
    return asyncio.create_task(factory().run())


async def _stop_background(*tasks: asyncio.Task[None] | None) -> None:
    for task in tasks:
        if task is None:
            continue
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as error:  # noqa: BLE001
            logger.error(
                "background task 종료를 회수했습니다: error_type=%s",
                type(error).__name__,
            )


def _assemble(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    checkpointer: AsyncPostgresSaver,
    prompts: PromptSource,
    tokenizer: TiktokenCodec,
) -> Container:
    """엮기만 합니다. 여기에 조건 분기가 늘어나면 판단이 새어 들어온 것입니다."""
    gate = InMemoryApprovalGate()
    models = ModelRegistry(settings.llm.api_key.get_secret_value(), settings.llm.api_base)
    search = _search(settings, engine)
    index = _index(settings, engine)
    # 하나를 만들어 둘에 같이 넘깁니다. Langfuse 연결이 한 벌이어야 합니다.
    tracing = observability.build_callback_factory(settings.observability)
    return Container(
        settings=settings,
        analyze=_analysis(settings, engine, server, models, prompts, index, tracing),
        chat=_chat(settings, engine, server, models, prompts, search, checkpointer, tracing, gate),
        approve=ApprovalService(gate),
        context_classifier=build_live_context_classifier(
            models,
            prompts,
            tokenizer=tokenizer,
            callbacks=tracing,
            vectors=VectorCache(_live_embeddings(settings)),
        ),
        callback_origins=TrustedOrigins.of(
            settings.server.callback_origins, settings.server.internal_token.get_secret_value()
        ),
    )


def _live_dispatch(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
) -> LiveDispatchWorker:
    remote = HttpLiveContext(server)
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        CanonicalApplyPayloadCodec(),
        PgLiveProgressRepository(create_session_factory(engine)),
        tokenizer,
        PgSingleFlight(engine),
        token_threshold=settings.runtime.live_context_token_threshold,
        time_threshold_seconds=settings.runtime.live_context_time_threshold_seconds,
    )
    return LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=settings.runtime.live_context_poll_interval_seconds,
    )


def _chat(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    search: TranscriptSearch,
    checkpointer: AsyncPostgresSaver,
    tracing: observability.Callbacks,
    gate: InMemoryApprovalGate,
) -> ChatMessageService:
    runner = LangGraphAgentRunner(
        load_chat_policy(),
        models,
        prompts,
        default_catalog(),
        ToolDeps(search=search),
        TurnScopedContexts(
            HttpContextSource(server, settings.server.internal_token.get_secret_value())
        ),
        checkpointer,
        tracing,
    )
    return ChatMessageService(
        runner, gate, PgTurnLock(engine), settings.runtime.approval_timeout_seconds
    )


def _analysis(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    index: PgTranscriptIndex,
    tracing: observability.Callbacks,
) -> TranscriptAnalysisService:
    indexing = TranscriptIndexingService(
        index,
        TiktokenMeasure(settings.llm.embedding_model),
        settings.runtime.max_chunk_size,
    )
    return TranscriptAnalysisService(
        LangGraphAnalyzer(load_analysis_policy(), models, prompts, tracing),
        PgAnalysisArchive(create_session_factory(engine)),
        HttpAnalysisNotifier(server),
        indexing,
        PgSingleFlight(engine),
    )


def _live_embeddings(settings: Settings) -> OpenAIEmbeddings:
    """shortlist 의 의미 축입니다.

    전사 검색(`_search`)과 같은 모델을 쓰되 **저장소는 공유하지 않습니다.** 회의 하나의 후보가
    100개 남짓이라 색인이 필요 없고, `VectorCache` 가 내용 해시로 in-process 캐시합니다.
    """
    return build_embeddings(
        settings.llm.embedding_model,
        settings.llm.api_key.get_secret_value(),
        settings.llm.embedding_api_base,
    )


def _index(settings: Settings, engine: AsyncEngine) -> PgTranscriptIndex:
    return PgTranscriptIndex(create_session_factory(engine), _embeddings(settings))


def _search(settings: Settings, engine: AsyncEngine) -> TranscriptSearch:
    """정책이 고른 레인만 조립합니다. 둘 이상이면 RRF로 합칩니다."""
    policy = RetrievalPolicy()
    factory = create_session_factory(engine)
    lanes: list[TranscriptSearch] = []
    for channel in policy.lanes:
        if channel is RetrievalChannel.VECTOR:
            lanes.append(PgVectorSearch(factory, _embeddings(settings)))
        else:
            lanes.append(PgTrigramSearch(factory, policy.trigram_threshold))
    if len(lanes) == 1:
        return lanes[0]
    return FusedSearch(lanes, policy.rrf_k)


def _embeddings(settings: Settings) -> Embeddings:
    return build_embeddings(
        settings.llm.embedding_model,
        settings.llm.api_key.get_secret_value(),
        settings.llm.embedding_api_base,
    )


def _server_client(settings: ServerSettings) -> httpx.AsyncClient:
    """heymoa-server 전용입니다. **외부 provider와 클라이언트를 공유하지 않습니다** —
    인증이 다르고, 공유하면 내부 토큰이 남의 호스트로 나갈 길이 생깁니다."""
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=settings.timeout_seconds,
        headers={INTERNAL_TOKEN_HEADER: settings.internal_token.get_secret_value()},
    )


def _prompts(settings: ObservabilitySettings, fallbacks: Mapping[str, str]) -> PromptSource:
    """Langfuse를 안 켰으면 yml의 값이 곧 프롬프트입니다.

    켰으면 yml이 fallback이 됩니다. 조회가 실패해도 기동이 안 막히는 이유입니다.
    """
    return LangfusePrompts(fallbacks) if settings.tracing_enabled else StaticPrompts(fallbacks)


def _host_of(url: str) -> str:
    """로그에 자격증명을 싣지 않습니다. `@` 뒤만 남깁니다."""
    return url.rsplit("@", 1)[-1]
