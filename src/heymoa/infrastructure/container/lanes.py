import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.application.services.turn_context import TurnScopedContexts
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.approvals import InMemoryApprovalGate
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.persistence.analysis_archive import PgAnalysisArchive
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from heymoa.infrastructure.persistence.search import (
    PgTranscriptIndex,
)
from heymoa.infrastructure.policies.loading import (
    load_analysis_policy,
    load_chat_policy,
)
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["build_analysis", "build_chat"]


def build_chat(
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
