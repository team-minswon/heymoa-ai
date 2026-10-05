"""회의·프로젝트 분석의 조립입니다. 큐 소비자부터 실행·생성·결과 통지까지입니다."""

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

import httpx

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequestDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.meeting_analysis import ProjectRelationTargets
from heymoa.application.interfaces.proposal_index import ProposalIndexReader
from heymoa.application.interfaces.transcript_search import TranscriptIndexWriter
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.application.services.meeting_analysis.meeting_analysis_queue_service import (
    MeetingAnalysisQueueService,
)
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.application.services.meeting_analysis.meeting_readiness_service import (
    MeetingReadinessService,
)
from heymoa.application.services.project_analysis.project_analysis_queue_service import (
    ProjectAnalysisQueueService,
)
from heymoa.application.services.project_analysis.project_candidate_service import (
    ProjectCandidateService,
)
from heymoa.application.services.project_analysis.project_execution_service import (
    ProjectExecutionService,
)
from heymoa.application.services.project_analysis.project_generation_service import (
    ProjectGenerationService,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from heymoa.application.services.transcript_indexing_service import TranscriptIndexingService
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
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.analysis_runs import AnalysisRunObserver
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
from heymoa.infrastructure.persistence.live.meeting_progress_dao import MeetingProgressDao
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.infrastructure.persistence.runs.project_analysis_run_dao import ProjectAnalysisRunDao
from heymoa.infrastructure.persistence.runs.project_archive import (
    input_version as project_input_version,
)
from heymoa.infrastructure.persistence.search import (
    ProjectKnowledgeDao,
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
    policies: Policies,
    server: httpx.AsyncClient,
    execution: MeetingExecutionService,
    parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequestDto],
    callback_target: Callable[[str], CallbackTarget | None],
    intake: IntakeGate,
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        partial(build_async_sqs_client, policies.analysis_queue),
        settings.runtime.analysis_queue_name,
        MeetingAnalysisQueueService(
            HttpMeetingAnalysisRequests(server, parse), execution, callback_target
        ),
        workers=settings.runtime.analysis_workers,
        event_type="MEETING_ANALYSIS_REQUESTED",
        label="회의 분석",
        observer=QueueConsumerObserver(),
        queue_policy=policies.analysis_queue,
        intake=intake,
    )


def project_queue_consumer(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    execution: ProjectExecutionService,
    parse: Callable[[Mapping[str, Any]], ProjectAnalysisRequestDto],
    callback_target: Callable[[str], CallbackTarget | None],
    intake: IntakeGate,
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        partial(build_async_sqs_client, policies.analysis_queue),
        settings.runtime.project_queue_name,
        ProjectAnalysisQueueService(
            HttpProjectAnalysisRequests(server, parse), execution, callback_target
        ),
        workers=settings.runtime.analysis_workers,
        event_type="PROJECT_ANALYSIS_REQUESTED",
        label="프로젝트 분석",
        observer=QueueConsumerObserver(),
        queue_policy=policies.analysis_queue,
        intake=intake,
    )


def build_meeting_analysis(
    runtime: RuntimeSettings,
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    tracing: observability.Callbacks,
    index: TranscriptIndexWriter,
    projects: ProjectRelationTargets,
    proposals: ProposalIndexReader,
) -> MeetingExecutionService:
    """`proposals` 는 실시간 lane 의 명제 색인입니다. 관계 다듬기가 혼자인 명제의 후보를 세우는 데 씁니다."""
    # 모델 호출과 안건 요약 그래프는 회의 그래프 trace 아래로 이어지므로 회의 그래프만 콜백을 받습니다.
    observer = MeetingAnalysisObserver()
    runs = AnalysisRunObserver("meeting")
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
    return MeetingExecutionService(
        registry.get(MeetingAnalysisRunDao),
        LangGraphMeetingGeneration(
            MeetingGenerationService.from_policy(
                MeetingReadinessService(
                    registry.get(MeetingProgressDao),
                    policies.meeting_analysis.readiness_wait,
                ),
                generator,
                policies.meeting_analysis,
                relations=LangGraphRelationsDrafts(
                    generator,
                    LangGraphRelationRefiner(
                        generator,
                        policies.relations,
                        policies.meeting_analysis.relation_refinement,
                        relation_ledger(runtime, server, registry),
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
        lease_renewal=_lease_renewal(runtime, policies),
        report_regions=observer.report_regions,
        report_release=observer.report_release,
        report_event=runs.report_event,
        report_renewal=runs.report_renewal,
    )


def build_knowledge_index(policies: Policies, registry: Registry) -> MeasuredProjectKnowledgeIndex:
    """승인 항목 색인입니다. 회의 분석의 프로젝트 대비가 채우고, 채팅의 승인 지식 한 걸음이 읽습니다."""
    return MeasuredProjectKnowledgeIndex(
        registry.get(
            ProjectKnowledgeDao,
            embedding_batch=policies.meeting_analysis.project_candidates.index_embedding_batch,
        ),
        KnowledgeIndexObserver(),
    )


def build_project_candidates(
    settings: Settings,
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
) -> ProjectCandidateService:
    token = settings.server.internal_token.get_secret_value()
    policy = policies.meeting_analysis.project_candidates
    index = build_knowledge_index(policies, registry)
    return ProjectCandidateService(
        ProjectIndexSyncService(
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


def _lease_renewal(runtime: RuntimeSettings, policies: Policies) -> LeaseRenewalPolicy | None:
    """플래그를 끄면 None — claim 이 lane 정책의 `lease_seconds` 로 적히고 갱신 태스크가 없습니다."""
    return policies.analysis_queue.lease_renewal if runtime.analysis_lease_renewal_enabled else None


def build_project_analysis(
    runtime: RuntimeSettings,
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    tracing: observability.Callbacks,
) -> ProjectExecutionService:
    runs = AnalysisRunObserver("project")
    return ProjectExecutionService(
        registry.get(ProjectAnalysisRunDao),
        ProjectGenerationService(
            LangChainProjectGenerator(policies.project_analysis, models, prompts, tracing)
        ),
        HttpProjectResultNotifier(server),
        identifier_factory=new_tsid,
        input_version_factory=project_input_version,
        lease_seconds=policies.project_analysis.lease_seconds,
        lease_renewal=_lease_renewal(runtime, policies),
        report_stage=ProjectAnalysisObserver().report_stage,
        report_event=runs.report_event,
        report_renewal=runs.report_renewal,
    )
