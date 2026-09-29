import logging
import os
from collections.abc import Callable, Mapping
from typing import Any

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.meeting_analysis import ProjectRelationTargets
from heymoa.application.interfaces.transcript_search import TranscriptIndex, TranscriptSearch
from heymoa.application.policies.runtime import DatabasePolicy, ProposalChangePolicy
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.limited_single_flight import LimitedSingleFlight
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.meeting_analysis_queue import QueuedMeetingAnalysis
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.meeting_generation import MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.application.services.note_deletion import DeletedNoteSweep, NoteDeletedHandler
from heymoa.application.services.project_candidates import ProjectCandidates
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.application.services.project_generation import ProjectGeneration
from heymoa.application.services.project_index_sync import ProjectIndexSync
from heymoa.application.services.proposal_changes import ProposalChangeService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator
from heymoa.infrastructure.agent.chatbot.runner import build_chat_runner
from heymoa.infrastructure.container.adapters import build_embeddings_source
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.analysis_capacity import AnalysisCapacityObserver
from heymoa.infrastructure.observability.knowledge_graph import (
    MeasuredGraphTraverser,
    TraversalObserver,
)
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver
from heymoa.infrastructure.observability.project_analysis import ProjectAnalysisObserver
from heymoa.infrastructure.observability.project_candidates import ProjectCandidatesObserver
from heymoa.infrastructure.observability.project_knowledge import (
    KnowledgeReadObserver,
    MeasuredProjectKnowledge,
)
from heymoa.infrastructure.observability.project_knowledge_index import (
    KnowledgeIndexObserver,
    MeasuredProjectKnowledgeIndex,
)
from heymoa.infrastructure.observability.proposal_changes import ProposalChangeObserver
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from heymoa.infrastructure.persistence.live.analysis_progress import PgMeetingAnalysisProgress
from heymoa.infrastructure.persistence.live.feed import PgLiveFeedProgress
from heymoa.infrastructure.persistence.locks import PgSingleFlight, PgTurnLock
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version
from heymoa.infrastructure.persistence.project_analysis import PgProjectRuns
from heymoa.infrastructure.persistence.project_archive import input_version as project_input_version
from heymoa.infrastructure.persistence.search import (
    PgProjectKnowledgeIndex,
    PgProposalIndex,
    PgTranscriptUnits,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.live_client import HttpLiveClient
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.proposal_changes import HttpProposalChangeFeed
from heymoa.infrastructure.workers.deleted_note_sweep import (
    SWEEP_INTERVAL_SECONDS,
    DeletedNoteSweepWorker,
)
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.proposal_changes import ProposalChangeWorker
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer, SqsConsumer

# lane 마다 조립 함수가 하나라 250줄을 넘어도 한 파일에 둡니다. 무엇이 무엇에 꽂히는지 한곳에서 읽기 위해서입니다.
__all__ = [
    "analysis_queue_consumer",
    "build_analysis_running",
    "build_chat",
    "build_meeting_analysis",
    "build_project_analysis",
    "build_project_candidates",
    "deleted_note_sweep",
    "live_dispatch",
    "queue_consumer",
    "proposal_changes",
]


def live_dispatch(
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
    *,
    database_capacity: int,
) -> LiveDispatchWorker:
    lane = policies.lane
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    session_factory = create_session_factory(engine)
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        JsonApplyRequestWriter(),
        PgLiveProgressRepository(session_factory),
        tokenizer,
        PgSingleFlight(engine),
        PgTranscriptUnits(session_factory),
        deleted_notes=PgDeletedNotes(session_factory),
        lane=lane,
        max_concurrency=_pool_capped(
            "실시간", lane.max_concurrency, policies.database, database_capacity
        ),
    )
    return LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=lane.poll_interval_seconds,
    )


def proposal_changes(
    settings: Settings, policies: Policies, engine: AsyncEngine, server: httpx.AsyncClient
) -> ProposalChangeWorker:
    session_factory = create_session_factory(engine)
    service = ProposalChangeService(
        HttpProposalChangeFeed(server),
        PgLiveFeedProgress(session_factory),
        PgProposalIndex(
            session_factory,
            build_embeddings_source(settings, policies),
            policies.indexing.revival_batches,
        ),
        running=PgSingleFlight(engine),
        feed_policy=_feed_policy(policies, settings.database.capacity),
        deleted_notes=PgDeletedNotes(session_factory),
    )
    return ProposalChangeWorker(
        service,
        ProposalChangeObserver(),
        interval_seconds=settings.runtime.candidate_feed_interval_seconds,
    )


def queue_consumer(settings: Settings, engine: AsyncEngine) -> SqsConsumer:
    deleted = PgDeletedNotes(create_session_factory(engine))
    return SqsConsumer(
        _sqs_client(),
        settings.runtime.queue_name,
        {"NOTE_DELETED": NoteDeletedHandler(deleted)},
    )


def analysis_queue_consumer(
    settings: Settings,
    server: httpx.AsyncClient,
    execution: MeetingExecution,
    slots: LimitedSingleFlight,
    parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequest],
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        _sqs_client(),
        settings.runtime.analysis_queue_name,
        QueuedMeetingAnalysis(HttpMeetingAnalysisRequests(server, parse), execution),
        slots,
    )


def _sqs_client() -> Any:
    import boto3  # 꺼 둔 배포는 싣지 않습니다

    return boto3.client("sqs", region_name=os.environ.get("AWS_REGION") or None)


def deleted_note_sweep(engine: AsyncEngine) -> DeletedNoteSweepWorker:
    service = DeletedNoteSweep(PgDeletedNotes(create_session_factory(engine)))
    return DeletedNoteSweepWorker(service, interval_seconds=SWEEP_INTERVAL_SECONDS)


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
    runner = build_chat_runner(
        policies,
        models,
        prompts,
        server=server,
        token=settings.server.internal_token.get_secret_value(),
        search=search,
        provider=None,
        checkpointer=checkpointer,
        tracing=tracing,
    )
    return ChatMessageService(runner, PgTurnLock(engine))


def _feed_policy(policies: Policies, capacity: int) -> ProposalChangePolicy:
    """피드도 회의마다 잠금 연결을 쥐고 그 안에서 연결을 하나 더 씁니다. 실시간과 같은 몫으로 자릅니다."""
    feed = policies.candidate_feed
    capped = _pool_capped("명제 변경 피드", feed.max_concurrency, policies.database, capacity)
    return feed.model_copy(update={"max_concurrency": capped})


def _pool_capped(lane: str, configured: int, pool: DatabasePolicy, capacity: int) -> int:
    """**설정이 풀의 몫보다 크면 상한이 아무것도 안 막습니다.**

    회의들이 lock 으로 풀을 다 먹고, 그 다음 원장 쓰기가 커넥션을 기다리는데 그 쓰기가
    끝나야 lock 이 풀립니다. 설정을 믿지 않고 여기서 자릅니다.

    **하한이 하나입니다.** 자르기가 lane 을 세우면 안 됩니다 — 상한이 0 이면 첫 회의가
    limiter 에서 영원히 기다려 tick 이 끝나지 않습니다. 풀이 회의 하나도 못 감당하는
    것은 풀 설정의 문제이고, 그쪽은 커넥션 대기로 드러납니다.
    """
    safe = max(1, capacity // pool.live_pool_share)
    if configured <= safe:
        return configured
    logger.warning(
        "%s 동시 실행 상한을 커넥션 풀에 맞춰 낮춥니다: configured=%d capped=%d pool=%d",
        lane,
        configured,
        safe,
        capacity,
    )
    return safe


def build_meeting_analysis(
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    tracing: observability.Callbacks,
    running: SingleFlight,
    index: TranscriptIndex,
    projects: ProjectRelationTargets,
) -> MeetingExecution:
    sessions = create_session_factory(engine)
    return MeetingExecution(
        PgMeetingRuns(sessions),
        running,
        MeetingGeneration.from_policy(
            MeetingReadinessCheck(
                PgMeetingAnalysisProgress(sessions), policies.meeting_analysis.readiness_wait
            ),
            LangChainMeetingGenerator(policies.meeting_analysis, models, prompts, tracing),
            policies.meeting_analysis,
            projects=projects,
        ),
        HttpMeetingResultNotifier(server),
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=TranscriptIndexingService(
            index,
            TiktokenMeasure(policies.gateway.embedding.model),
            policies.indexing.max_chunk_size,
        ),
        indexing_timeout_seconds=policies.indexing.timeout_seconds,
        report_regions=MeetingAnalysisObserver().report_regions,
    )


def build_project_candidates(
    settings: Settings, policies: Policies, engine: AsyncEngine, server: httpx.AsyncClient
) -> ProjectCandidates:
    token = settings.server.internal_token.get_secret_value()
    policy = policies.meeting_analysis.project_candidates
    index = MeasuredProjectKnowledgeIndex(
        PgProjectKnowledgeIndex(
            create_session_factory(engine),
            build_embeddings_source(settings, policies),
            policy.index_embedding_batch,
        ),
        KnowledgeIndexObserver(),
    )
    return ProjectCandidates(
        ProjectIndexSync(
            MeasuredProjectKnowledge(
                HttpProjectKnowledge(server, token, policies.server_reads), KnowledgeReadObserver()
            ),
            index,
        ),
        index,
        MeasuredGraphTraverser(
            GraphRetriever(
                HttpKnowledgeGraph(server, token, policies.server_reads), policies.knowledge_graph
            ),
            TraversalObserver(),
        ),
        policy,
        ProjectCandidatesObserver(),
    )


def build_project_analysis(
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    tracing: observability.Callbacks,
    running: SingleFlight,
) -> ProjectExecution:
    sessions = create_session_factory(engine)
    return ProjectExecution(
        PgProjectRuns(sessions),
        running,
        ProjectGeneration(
            LangChainProjectGenerator(policies.project_analysis, models, prompts, tracing)
        ),
        HttpProjectResultNotifier(server),
        identifier_factory=new_tsid,
        input_version_factory=project_input_version,
        report_stage=ProjectAnalysisObserver().report_stage,
    )


def build_analysis_running(
    engine: AsyncEngine, pool: DatabasePolicy, *, capacity: int
) -> LimitedSingleFlight:
    if capacity < 2:
        raise ValueError("분석 잠금과 상태 저장에는 DB 연결이 최소 두 개 필요합니다")
    return LimitedSingleFlight(
        PgSingleFlight(engine),
        max(1, capacity // pool.analysis_pool_share),
        AnalysisCapacityObserver().report_claim,
    )
