import os
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequest
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.meeting_analysis import ProjectRelationTargets
from heymoa.application.interfaces.proposal_index import ShortlistIndex
from heymoa.application.interfaces.proposal_search import ProposalSearch
from heymoa.application.interfaces.relations import RelationArrivals, RelationJudge
from heymoa.application.interfaces.transcript_search import TranscriptIndex, TranscriptSearch
from heymoa.application.policies.runtime import DatabasePolicy
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.limited_single_flight import AnalysisSlots, LimitedSingleFlight
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.indexing import LiveIndexService
from heymoa.application.services.meeting_analysis_queue import QueuedMeetingAnalysis
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.meeting_generation import AgendaRoute, MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.application.services.note_deletion import DeletedNoteSweep, NoteDeletedHandler
from heymoa.application.services.project_analysis_queue import QueuedProjectAnalysis
from heymoa.application.services.project_candidates import ProjectCandidates
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.application.services.project_generation import ProjectGeneration
from heymoa.application.services.project_index_sync import ProjectIndexSync
from heymoa.application.services.relations.flow import LiveRelationService
from heymoa.application.services.relations.stage import RelationStage
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.agenda_graph import LangGraphAgendaSummarizer
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator
from heymoa.infrastructure.agent.chatbot.runner import build_chat_runner
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.agent.live.relations.jev_judge import JevRelationJudge
from heymoa.infrastructure.agent.live.relations.judge import LiveRelationJudge
from heymoa.infrastructure.config.settings import RuntimeSettings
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
from heymoa.infrastructure.observability.live_relations import LiveRelationObserver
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
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from heymoa.infrastructure.persistence.live.analysis_progress import PgMeetingAnalysisProgress
from heymoa.infrastructure.persistence.meeting_analysis import PgMeetingRuns
from heymoa.infrastructure.persistence.meeting_archive import input_version
from heymoa.infrastructure.persistence.project_analysis import PgProjectRuns
from heymoa.infrastructure.persistence.project_archive import input_version as project_input_version
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    PgProjectKnowledgeIndex,
    PgProposalIndex,
    PgTranscriptUnits,
)
from heymoa.infrastructure.persistence.turn_lock import ValkeyTurnLock
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.live_client import HttpLiveClient
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.project_requests import HttpProjectAnalysisRequests
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from heymoa.infrastructure.workers.deleted_note_sweep import (
    SWEEP_INTERVAL_SECONDS,
    DeletedNoteSweepWorker,
)
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
from heymoa.infrastructure.workers.live_relations import LiveRelationWorker
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer, SqsConsumer

# lane 마다 조립 함수가 하나라 250줄을 넘어도 한 파일에 둡니다. 무엇이 무엇에 꽂히는지 한곳에서 읽기 위해서입니다.
__all__ = [
    "build_analysis_running",
    "build_chat",
    "build_judge_client",
    "build_meeting_analysis",
    "build_project_analysis",
    "build_project_candidates",
    "deleted_note_sweep",
    "live_dispatch",
    "live_index",
    "meeting_queue_consumer",
    "project_queue_consumer",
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
    *,
    embeddings: Embeddings,
    judge_client: httpx.AsyncClient | None,
    tracing: observability.Callbacks,
) -> tuple[LiveDispatchWorker, LiveRelationWorker | None]:
    """분류 cycle 과 관계 흐름입니다. 관계 흐름은 cycle 의 신호를 받아야 해서 같은 자리에서 세웁니다.

    관계 스위치가 꺼져 있으면 관계 흐름을 세우지 않습니다.
    """
    lane = policies.lane
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    session_factory = create_session_factory(engine)
    judge = _judge(policies, judge_client)
    progress = PgLiveProgressRepository(session_factory)
    index = PgProposalIndex(
        session_factory,
        embeddings,
        policies.indexing.revival_batches,
    )
    stage = _relations(settings, policies, server, progress, index, models, judge)
    relations = (
        None
        if stage is None
        else LiveRelationService(
            LangGraphRelationFlow(
                stage,
                judge_seconds=lane.relation_timeout_seconds,
                ledger_seconds=lane.relation_ledger_seconds,
                max_concurrency=lane.relation_max_concurrency,
                callbacks=tracing,
            ),
            remote,
            progress,
            notes_per_tick=lane.relation_notes_per_tick,
        )
    )
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        JsonApplyRequestWriter(),
        progress,
        tokenizer,
        PgTranscriptUnits(session_factory),
        index,
        judge=judge,
        judgement=policies.live.judge,
        deleted_notes=PgDeletedNotes(session_factory),
        lane=lane,
        gate=lane.gate_with_relations if settings.runtime.live_relations_enabled else lane.gate,
        max_concurrency=lane.max_concurrency,
        context_lines=policies.live.max_context_segments,
        relations=relations,
    )
    worker = LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=lane.poll_interval_seconds,
    )
    if relations is None:
        return worker, None
    return worker, LiveRelationWorker(
        relations, LiveRelationObserver(), interval_seconds=lane.relation_poll_seconds
    )


def live_index(
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    *,
    embeddings: Embeddings,
) -> LiveIndexWorker:
    """실시간 cycle 밖에서 색인을 따라잡는 작업입니다. 서버에는 끝난 회의에만 한 번 묻습니다."""
    session_factory = create_session_factory(engine)
    progress = PgLiveProgressRepository(session_factory)
    index = PgProposalIndex(
        session_factory,
        embeddings,
        policies.indexing.revival_batches,
    )
    service = LiveIndexService(
        HttpLiveClient(server, policies.live.max_context_segments),
        progress,
        index,
        lane=policies.lane,
        deleted_notes=PgDeletedNotes(session_factory),
    )
    return LiveIndexWorker(
        service, LiveIndexObserver(), interval_seconds=policies.lane.index_interval_seconds
    )


def build_judge_client(settings: Settings, policies: Policies) -> httpx.AsyncClient | None:
    """명제 판정 요청 한 벌입니다. 회의 본문이 판정 제공자로 나가므로 스위치가 꺼져 있으면 만들지 않습니다.

    실시간 cycle 과 색인 작업이 나눠 쓰고, 닫는 것은 만든 `container()` 입니다.
    """
    if not policies.lane.judge_enabled:
        return None
    origin = urlsplit(settings.llm.base_url)
    return httpx.AsyncClient(
        base_url=f"{origin.scheme}://{origin.netloc}",
        headers={"Authorization": f"Bearer {settings.llm.api_key.get_secret_value()}"},
    )


def _judge(policies: Policies, client: httpx.AsyncClient | None) -> PropositionJudge | None:
    if client is None:
        return None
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
    """관계 흐름의 규칙입니다. 스위치가 꺼져 있으면 실시간 lane 은 관계를 만들지 않습니다.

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
        observer=QueueConsumerObserver(),
    )


def meeting_queue_consumer(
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
        event_type="MEETING_ANALYSIS_REQUESTED",
        label="회의 분석",
        observer=QueueConsumerObserver(),
    )


def project_queue_consumer(
    settings: Settings,
    server: httpx.AsyncClient,
    execution: ProjectExecution,
    slots: LimitedSingleFlight,
    parse: Callable[[Mapping[str, Any]], ProjectAnalysisRequest],
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        _sqs_client(),
        settings.runtime.project_queue_name,
        QueuedProjectAnalysis(HttpProjectAnalysisRequests(server, parse), execution),
        slots,
        event_type="PROJECT_ANALYSIS_REQUESTED",
        label="프로젝트 분석",
        observer=QueueConsumerObserver(),
    )


def _sqs_client() -> Any:
    import boto3  # 꺼 둔 배포는 싣지 않습니다

    return boto3.client("sqs", region_name=os.environ.get("AWS_REGION") or None)


def deleted_note_sweep(engine: AsyncEngine) -> DeletedNoteSweepWorker:
    service = DeletedNoteSweep(PgDeletedNotes(create_session_factory(engine)))
    return DeletedNoteSweepWorker(service, interval_seconds=SWEEP_INTERVAL_SECONDS)


_CONNECTIONS_PER_RUN = 2
"""분석 실행 하나가 쓰는 연결 수입니다. 상태 쓰기와 곁 색인입니다."""


def build_chat(
    settings: Settings,
    policies: Policies,
    stream: valkey.Redis,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    searches: tuple[TranscriptSearch, ProposalSearch],
    checkpointer: AsyncPostgresSaver,
    tracing: observability.Callbacks,
) -> ChatMessageService:
    """`searches` 는 채팅 도구가 찾는 두 색인(전사, 명제)입니다."""
    search, proposals = searches
    runner = build_chat_runner(
        policies,
        models,
        prompts,
        server=server,
        token=settings.server.internal_token.get_secret_value(),
        search=search,
        proposals=proposals,
        provider=None,
        external_writes=settings.runtime.external_writes_enabled,
        checkpointer=checkpointer,
        tracing=tracing,
    )
    return ChatMessageService(runner, ValkeyTurnLock(stream, policies.turn_lock))


def build_meeting_analysis(
    runtime: RuntimeSettings,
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
    # 모델 호출과 안건 요약 그래프는 회의 그래프 trace 아래로 이어지므로 회의 그래프만 콜백을 받습니다.
    observer = MeetingAnalysisObserver()
    generator = LangChainMeetingGenerator(
        policies.meeting_analysis,
        models,
        prompts,
        observer=observer,
        decision=policies.live.judge.criteria.get(ProposalKind.DECISION),
    )
    agendas = (
        AgendaRoute(
            LangGraphAgendaSummarizer(generator, policies.meeting_analysis.agenda_summary),
            runtime.meeting_summary_relations_enabled,
            observer.report_agenda_summary,
        )
        if runtime.meeting_agenda_summary_enabled
        else None
    )
    return MeetingExecution(
        PgMeetingRuns(sessions),
        running,
        LangGraphMeetingGeneration(
            MeetingGeneration.from_policy(
                MeetingReadinessCheck(
                    PgMeetingAnalysisProgress(sessions), policies.meeting_analysis.readiness_wait
                ),
                generator,
                policies.meeting_analysis,
                projects=projects,
                agendas=agendas,
                report_evaluation=observer.report_evaluation,
            ),
            tracing,
            observer,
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
        lease_seconds=policies.meeting_analysis.lease_seconds,
        report_regions=observer.report_regions,
    )


def build_project_candidates(
    settings: Settings,
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    embeddings: Embeddings,
) -> ProjectCandidates:
    token = settings.server.internal_token.get_secret_value()
    policy = policies.meeting_analysis.project_candidates
    index = MeasuredProjectKnowledgeIndex(
        PgProjectKnowledgeIndex(
            create_session_factory(engine),
            embeddings,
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
) -> ProjectExecution:
    sessions = create_session_factory(engine)
    return ProjectExecution(
        PgProjectRuns(sessions),
        ProjectGeneration(
            LangChainProjectGenerator(policies.project_analysis, models, prompts, tracing)
        ),
        HttpProjectResultNotifier(server),
        identifier_factory=new_tsid,
        input_version_factory=project_input_version,
        lease_seconds=policies.project_analysis.lease_seconds,
        report_stage=ProjectAnalysisObserver().report_stage,
    )


def build_analysis_running(pool: DatabasePolicy) -> AnalysisSlots:
    """분석 자리를 회의·프로젝트로 나눕니다. 합은 연결 예산이 허락한 총 자리 그대로입니다.

    프로젝트가 총 자리의 절반(내림, 최소 하나)을 갖고 회의가 나머지입니다. 총 자리가 하나면 각각 하나라
    예산을 조금 넘깁니다.
    """
    total = max(1, pool.analysis_share // _CONNECTIONS_PER_RUN)
    project = max(1, total // 2)
    return AnalysisSlots(
        meeting=LimitedSingleFlight(
            max(1, total - project), AnalysisCapacityObserver("meeting").report_claim
        ),
        project=LimitedSingleFlight(project, AnalysisCapacityObserver("project").report_claim),
    )
