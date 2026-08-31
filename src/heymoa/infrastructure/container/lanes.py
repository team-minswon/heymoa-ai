import logging

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.services.candidate_feed import CandidateFeedService
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.container.adapters import build_embeddings_source
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.candidate_feed import CandidateFeedObserver
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive
from heymoa.infrastructure.persistence.engine import POOL_CAPACITY, create_session_factory
from heymoa.infrastructure.persistence.live_context import PgLiveProgressRepository
from heymoa.infrastructure.persistence.live_context.feed import PgLiveFeedProgress
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from heymoa.infrastructure.persistence.search import (
    PgContextIndex,
    PgTranscriptIndex,
    PgTranscriptUnits,
)
from heymoa.infrastructure.policies.loading import (
    load_analysis_policy,
    load_chat_policy,
)
from heymoa.infrastructure.server.candidate_feed import HttpCandidateFeed
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.live_context import HttpLiveContext
from heymoa.infrastructure.server.live_context_payload import CanonicalApplyPayloadCodec
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.workers.candidate_feed import CandidateFeedWorker
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker

__all__ = ["build_analysis", "build_chat", "candidate_feed", "live_dispatch"]


def live_dispatch(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
) -> LiveDispatchWorker:
    remote = HttpLiveContext(server)
    session_factory = create_session_factory(engine)
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        CanonicalApplyPayloadCodec(),
        PgLiveProgressRepository(session_factory),
        tokenizer,
        PgSingleFlight(engine),
        PgTranscriptUnits(session_factory),
        max_concurrency=_live_concurrency(settings.runtime.live_context_max_concurrency),
        token_threshold=settings.runtime.live_context_token_threshold,
        time_threshold_seconds=settings.runtime.live_context_time_threshold_seconds,
    )
    return LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=settings.runtime.live_context_poll_interval_seconds,
    )


def candidate_feed(
    settings: Settings, engine: AsyncEngine, server: httpx.AsyncClient
) -> CandidateFeedWorker:
    session_factory = create_session_factory(engine)
    service = CandidateFeedService(
        HttpCandidateFeed(server),
        PgLiveFeedProgress(session_factory),
        PgContextIndex(session_factory, build_embeddings_source(settings)),
    )
    return CandidateFeedWorker(
        service,
        CandidateFeedObserver(),
        interval_seconds=settings.runtime.candidate_feed_interval_seconds,
    )


logger = logging.getLogger(__name__)


def build_chat(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    search: TranscriptSearch,
    checkpointer: AsyncPostgresSaver,
    tracing: observability.Callbacks,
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
    return ChatMessageService(runner, PgTurnLock(engine))


def build_analysis(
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


SAFE_LIVE_CONCURRENCY = POOL_CAPACITY // 3
"""실시간 lane 이 동시에 끌 수 있는 회의 수입니다.

**회의 수이지 커넥션 수가 아닙니다.** 회의 하나가 최대 둘을 씁니다 — advisory lock 을
cycle 내내 쥐고, 그 안에서 원장 쓰기가 하나 더. 풀 15 면 회의 5 개가 최대 10 을 쓰고
채팅·분석에 5 가 남습니다.

**정확히 3분의 1 이어야 할 이유는 없습니다.** 남는 몫이 다른 lane 에 모자라기 시작하면
내리고, 회의가 줄서서 밀리기 시작하면 풀과 함께 올립니다.
"""


def _live_concurrency(configured: int) -> int:
    """**설정이 풀보다 크면 상한이 아무것도 안 막습니다.**

    회의들이 lock 으로 풀을 다 먹고, 그 다음 원장 쓰기가 커넥션을 기다리는데 그 쓰기가
    끝나야 lock 이 풀립니다. 설정을 믿지 않고 여기서 자릅니다.
    """
    if configured <= SAFE_LIVE_CONCURRENCY:
        return configured
    logger.warning(
        "실시간 동시 실행 상한을 커넥션 풀에 맞춰 낮춥니다: configured=%d capped=%d pool=%d",
        configured,
        SAFE_LIVE_CONCURRENCY,
        POOL_CAPACITY,
    )
    return SAFE_LIVE_CONCURRENCY
