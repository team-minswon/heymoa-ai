import logging

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.policies.runtime import DatabasePolicy, LiveLanePolicy
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live_context import PgLiveProgressRepository
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from heymoa.infrastructure.persistence.search import (
    PgTranscriptIndex,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.live_context import HttpLiveContext
from heymoa.infrastructure.server.live_context_payload import CanonicalApplyPayloadCodec
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker

__all__ = ["build_analysis", "build_chat", "live_dispatch"]


def live_dispatch(
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
) -> LiveDispatchWorker:
    lane = policies.lane
    remote = HttpLiveContext(server, policies.live.max_context_segments)
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        CanonicalApplyPayloadCodec(),
        PgLiveProgressRepository(create_session_factory(engine)),
        tokenizer,
        PgSingleFlight(engine),
        max_concurrency=_live_concurrency(lane, policies.database),
        token_threshold=lane.token_threshold,
        time_threshold_seconds=lane.time_threshold_seconds,
    )
    return LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=lane.poll_interval_seconds,
    )


logger = logging.getLogger(__name__)


def build_chat(
    settings: Settings,
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    search: TranscriptSearch,
    checkpointer: AsyncPostgresSaver,
    tracing: observability.Callbacks,
) -> ChatMessageService:
    runner = LangGraphAgentRunner(
        policies.chat,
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
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    index: PgTranscriptIndex,
    tracing: observability.Callbacks,
) -> TranscriptAnalysisService:
    indexing = TranscriptIndexingService(
        index,
        TiktokenMeasure(policies.gateway.embedding.model),
        policies.indexing.max_chunk_size,
    )
    return TranscriptAnalysisService(
        LangGraphAnalyzer(policies.analysis, models, prompts, tracing),
        PgAnalysisArchive(create_session_factory(engine)),
        HttpAnalysisNotifier(server),
        indexing,
        PgSingleFlight(engine),
    )


_POOL_SHARE = 3
"""실시간 lane 이 커넥션 풀에서 가져갈 수 있는 몫의 역수입니다.

회의 하나가 최대 둘을 씁니다 — advisory lock 을 cycle 내내 쥐고, 그 안에서 원장 쓰기가
하나 더. 나머지가 채팅·분석 몫으로 남습니다.
"""


def _live_concurrency(lane: LiveLanePolicy, pool: DatabasePolicy) -> int:
    """**설정이 풀의 몫보다 크면 상한이 아무것도 안 막습니다.**

    회의들이 lock 으로 풀을 다 먹고, 그 다음 원장 쓰기가 커넥션을 기다리는데 그 쓰기가
    끝나야 lock 이 풀립니다. 설정을 믿지 않고 여기서 자릅니다.
    """
    safe = pool.capacity // _POOL_SHARE
    if lane.max_concurrency <= safe:
        return lane.max_concurrency
    logger.warning(
        "실시간 동시 실행 상한을 커넥션 풀에 맞춰 낮춥니다: configured=%d capped=%d pool=%d",
        lane.max_concurrency,
        safe,
        pool.capacity,
    )
    return safe
