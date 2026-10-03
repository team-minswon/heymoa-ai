"""회의·프로젝트 분석의 조립입니다. 큐 소비자부터 실행·생성·결과 통지까지입니다."""

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequest
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.meeting_analysis import ProjectRelationTargets
from heymoa.application.interfaces.proposal_index import ShortlistIndex
from heymoa.application.interfaces.transcript_search import TranscriptIndex
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.meeting_analysis_queue import QueuedMeetingAnalysis
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.application.services.meeting_generation import AgendaRoute, MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.application.services.project_analysis_queue import QueuedProjectAnalysis
from heymoa.application.services.project_candidates import ProjectCandidates
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.application.services.project_generation import ProjectGeneration
from heymoa.application.services.project_index_sync import ProjectIndexSync
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.agenda_graph import LangGraphAgendaSummarizer
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator
from heymoa.infrastructure.agent.analysis.relation_refinement_graph import (
    LangGraphRelationRefiner,
    RelatedRanking,
)
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.adapters import build_async_sqs_client
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.live_lanes import relation_ledger
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.knowledge_graph import (
    MeasuredGraphTraverser,
    TraversalObserver,
)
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
from heymoa.infrastructure.persistence.database.gateway import Database
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live.analysis_progress import PgMeetingAnalysisProgress
from heymoa.infrastructure.persistence.runs.meeting import PgMeetingRuns
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.infrastructure.persistence.runs.project import PgProjectRuns
from heymoa.infrastructure.persistence.runs.project_archive import (
    input_version as project_input_version,
)
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    PgProjectKnowledgeIndex,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.server.project_notifier import HttpProjectResultNotifier
from heymoa.infrastructure.server.project_requests import HttpProjectAnalysisRequests
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer, IntakeGate

__all__ = [
    "build_knowledge_index",
    "build_meeting_analysis",
    "build_project_analysis",
    "build_project_candidates",
    "meeting_queue_consumer",
    "project_queue_consumer",
]


def meeting_queue_consumer(
    settings: Settings,
    server: httpx.AsyncClient,
    execution: MeetingExecution,
    parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequest],
    intake: IntakeGate,
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        build_async_sqs_client,
        settings.runtime.analysis_queue_name,
        QueuedMeetingAnalysis(HttpMeetingAnalysisRequests(server, parse), execution),
        workers=settings.runtime.analysis_workers,
        event_type="MEETING_ANALYSIS_REQUESTED",
        label="회의 분석",
        observer=QueueConsumerObserver(),
        intake=intake,
    )


def project_queue_consumer(
    settings: Settings,
    server: httpx.AsyncClient,
    execution: ProjectExecution,
    parse: Callable[[Mapping[str, Any]], ProjectAnalysisRequest],
    intake: IntakeGate,
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        build_async_sqs_client,
        settings.runtime.project_queue_name,
        QueuedProjectAnalysis(HttpProjectAnalysisRequests(server, parse), execution),
        workers=settings.runtime.analysis_workers,
        event_type="PROJECT_ANALYSIS_REQUESTED",
        label="프로젝트 분석",
        observer=QueueConsumerObserver(),
        intake=intake,
    )


def build_meeting_analysis(
    runtime: RuntimeSettings,
    policies: Policies,
    engine: AsyncEngine,
    database: Database,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    tracing: observability.Callbacks,
    index: TranscriptIndex,
    projects: ProjectRelationTargets,
    proposals: ShortlistIndex,
) -> MeetingExecution:
    """`proposals` 는 실시간 lane 의 명제 색인입니다. 관계 다듬기가 혼자인 명제의 후보를 세우는 데 씁니다."""
    sessions = create_session_factory(engine)
    # 모델 호출과 안건 요약 그래프는 회의 그래프 trace 아래로 이어지므로 회의 그래프만 콜백을 받습니다.
    observer = MeetingAnalysisObserver()
    generator = LangChainMeetingGenerator(
        policies.meeting_analysis,
        models,
        prompts,
        observer=observer,
        relations=policies.relations,
        decision=policies.live.judge.criteria.get(ProposalKind.DECISION),
    )
    agendas = AgendaRoute(
        LangGraphAgendaSummarizer(generator, policies.meeting_analysis.agenda_summary),
        runtime.meeting_summary_relations_enabled,
        observer.report_agenda_summary,
    )
    return MeetingExecution(
        PgMeetingRuns(database),
        LangGraphMeetingGeneration(
            MeetingGeneration.from_policy(
                MeetingReadinessCheck(
                    PgMeetingAnalysisProgress(sessions), policies.meeting_analysis.readiness_wait
                ),
                generator,
                policies.meeting_analysis,
                relations=LangGraphRelationsDrafts(
                    generator,
                    LangGraphRelationRefiner(
                        generator,
                        policies.relations,
                        policies.meeting_analysis.relation_refinement,
                        relation_ledger(runtime, server, sessions),
                        RelatedRanking(proposals, policies.live.retrieval),
                        report_steps=partial(observer.report_steps, "refinement"),
                    ),
                    projects,
                    policies.meeting_analysis.assignment_window,
                    partial(observer.report_steps, "relations"),
                ),
                agendas=agendas,
                report_evaluation=observer.report_evaluation,
                report_refinement=observer.report_relation_refinement,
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


def build_knowledge_index(
    policies: Policies, engine: AsyncEngine, embeddings: Embeddings
) -> MeasuredProjectKnowledgeIndex:
    """승인 항목 색인입니다. 회의 분석의 프로젝트 대비가 채우고, 채팅의 승인 지식 한 걸음이 읽습니다."""
    return MeasuredProjectKnowledgeIndex(
        PgProjectKnowledgeIndex(
            create_session_factory(engine),
            embeddings,
            policies.meeting_analysis.project_candidates.index_embedding_batch,
        ),
        KnowledgeIndexObserver(),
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
    index = build_knowledge_index(policies, engine, embeddings)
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
    database: Database,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    tracing: observability.Callbacks,
) -> ProjectExecution:
    return ProjectExecution(
        PgProjectRuns(database),
        ProjectGeneration(
            LangChainProjectGenerator(policies.project_analysis, models, prompts, tracing)
        ),
        HttpProjectResultNotifier(server),
        identifier_factory=new_tsid,
        input_version_factory=project_input_version,
        lease_seconds=policies.project_analysis.lease_seconds,
        report_stage=ProjectAnalysisObserver().report_stage,
    )
