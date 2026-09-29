import logging
import os
import socket
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.meeting_analysis import ProjectRelationTargets
from heymoa.application.interfaces.proposal_index import ShortlistIndex
from heymoa.application.interfaces.relations import RelationArrivals, RelationJudge
from heymoa.application.interfaces.transcript_search import TranscriptIndex, TranscriptSearch
from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.limited_single_flight import LimitedSingleFlight
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.indexing import LiveIndexService
from heymoa.application.services.meeting_analysis_queue import QueuedMeetingAnalysis
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.meeting_generation import MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.application.services.note_deletion import DeletedNoteSweep, NoteDeletedHandler
from heymoa.application.services.project_candidates import ProjectCandidates
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.application.services.project_generation import ProjectGeneration
from heymoa.application.services.project_index_sync import ProjectIndexSync
from heymoa.application.services.relations.stage import RelationStage
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator
from heymoa.infrastructure.agent.chatbot.runner import build_chat_runner
from heymoa.infrastructure.agent.live.relations.jev_judge import JevRelationJudge
from heymoa.infrastructure.agent.live.relations.judge import LiveRelationJudge
from heymoa.infrastructure.container.adapters import build_embeddings_source
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.decisions import JevDecisions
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
from heymoa.infrastructure.observability.live_index import LiveIndexObserver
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
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from heymoa.infrastructure.persistence.live.analysis_progress import PgMeetingAnalysisProgress
from heymoa.infrastructure.persistence.live_events import ValkeyLiveEvents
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
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.live_client import HttpLiveClient
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from heymoa.infrastructure.workers.deleted_note_sweep import (
    SWEEP_INTERVAL_SECONDS,
    DeletedNoteSweepWorker,
)
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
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
    "live_index",
    "queue_consumer",
]


def live_dispatch(
    settings: Settings,
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
    models: ModelRegistry,
    stream: valkey.Redis,
    *,
    database_capacity: int,
) -> LiveDispatchWorker:
    lane = policies.lane
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    session_factory = create_session_factory(engine)
    judge = _judge(settings, policies)
    progress = PgLiveProgressRepository(session_factory)
    index = PgProposalIndex(
        session_factory,
        build_embeddings_source(settings, policies),
        policies.indexing.revival_batches,
    )
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        JsonApplyRequestWriter(),
        progress,
        tokenizer,
        PgSingleFlight(engine),
        PgTranscriptUnits(session_factory),
        index,
        judge=judge,
        judgement=policies.live.judge,
        events=ValkeyLiveEvents(
            stream,
            # 인스턴스마다 다른 소비자 이름이어야 죽은 인스턴스의 pending 을 산 쪽이 가져갑니다.
            consumer=f"{socket.gethostname()}:{os.getpid()}",
            stale_claim_seconds=lane.stale_claim_seconds,
        ),
        deleted_notes=PgDeletedNotes(session_factory),
        lane=lane,
        gate=lane.gate_with_relations if settings.runtime.live_relations_enabled else lane.gate,
        max_concurrency=_pool_capped(
            "실시간", lane.max_concurrency, policies.database, database_capacity
        ),
        context_lines=policies.live.max_context_segments,
        relations=_relations(settings, policies, server, progress, index, models, judge),
    )
    return LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=lane.poll_interval_seconds,
    )


def live_index(
    settings: Settings,
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    models: ModelRegistry,
) -> LiveIndexWorker:
    """실시간 cycle 밖에서 색인을 따라잡는 작업입니다. 서버에는 끝난 회의에만 한 번 묻습니다.

    관계 단계는 cycle 과 같은 조립으로 따로 세웁니다. 끝난 회의의 남은 관계 도착을 여기서 묻습니다.
    """
    session_factory = create_session_factory(engine)
    progress = PgLiveProgressRepository(session_factory)
    index = PgProposalIndex(
        session_factory,
        build_embeddings_source(settings, policies),
        policies.indexing.revival_batches,
    )
    service = LiveIndexService(
        HttpLiveClient(server, policies.live.max_context_segments),
        progress,
        index,
        running=PgSingleFlight(engine),
        lane=policies.lane,
        relations=_relations(
            settings, policies, server, progress, index, models, _judge(settings, policies)
        ),
    )
    return LiveIndexWorker(
        service, LiveIndexObserver(), interval_seconds=policies.lane.index_interval_seconds
    )


def _judge(settings: Settings, policies: Policies) -> PropositionJudge | None:
    """명제 판정자입니다. 회의 본문이 판정 제공자로 나가므로 스위치가 꺼져 있으면 만들지 않습니다."""
    if not policies.lane.judge_enabled:
        return None
    origin = urlsplit(settings.llm.base_url)
    client = httpx.AsyncClient(
        base_url=f"{origin.scheme}://{origin.netloc}",
        headers={"Authorization": f"Bearer {settings.llm.api_key.get_secret_value()}"},
    )
    return JevDecisions(
        client,
        model=policies.live.judge.model,
        timeout_seconds=policies.lane.judge_timeout_seconds,
    )


def _relations(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    arrivals: RelationArrivals,
    index: ShortlistIndex,
    models: ModelRegistry,
    judge: PropositionJudge | None,
) -> RelationStage | None:
    """관계 단계입니다. 스위치가 꺼져 있으면 실시간 lane 은 관계를 만들지 않습니다.

    판정자가 `jev` 이고 판정자가 조립돼 있으면 Jev 로, 아니면 LLM 으로 판정합니다.
    """
    if not settings.runtime.live_relations_enabled:
        return None
    relation_judge: RelationJudge
    if policies.relations.judge == "jev" and judge is not None:
        relation_judge = JevRelationJudge(judge, threshold=policies.relations.judge_threshold)
    else:
        spec = policies.live.context
        relation_judge = LiveRelationJudge(
            models.chat_model(spec, max_retries=0, output_token_limit=spec.output_token_limit),
            configured_model_version(spec),
            policies.relations,
        )
    return RelationStage(
        HttpRelationLedger(server),
        arrivals,
        relation_judge,
        policies.relations,
        index,
        policies.live.retrieval,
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
