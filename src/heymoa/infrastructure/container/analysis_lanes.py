"""회의·프로젝트 분석의 조립입니다. 큐 소비자부터 실행·생성·결과 통지까지입니다."""

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

import httpx

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingRegionGeneration,
    ProjectRelationTargets,
)
from heymoa.application.interfaces.project_knowledge_index import ProjectKnowledgeRepository
from heymoa.application.interfaces.transcript_search import TranscriptIndexWriter
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.agendas.meeting_index import AgendaIndexingNotifier
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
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
from heymoa.application.services.meeting_record_index_sync_service import (
    MeetingRecordIndexSyncService,
)
from heymoa.application.services.note_reconnection import NoteReconnectionService
from heymoa.application.services.project_analysis.project_candidate_service import (
    ProjectCandidateService,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from heymoa.application.services.transcript_indexing_service import TranscriptIndexingService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases, to_summary_answer
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.analysis.agenda_graph import (
    LangGraphAgendaSummarizer,
)
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.note_reconnection import LangChainNoteReconnector
from heymoa.infrastructure.agent.languages import ByLanguageMeetingGeneration
from heymoa.infrastructure.container.adapters import build_async_sqs_client
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder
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
from heymoa.infrastructure.observability.model_references import UnknownReferenceObserver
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
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.live.meeting_progress_dao import MeetingProgressDao
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.infrastructure.persistence.search import (
    MeetingRecordDao,
    ProjectKnowledgeDao,
)
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases
from heymoa.infrastructure.server.agendas import HttpNoteAgendas
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.meeting_records import HttpMeetingRecords
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests
from heymoa.infrastructure.server.note_reconnections import HttpNoteReconnectionRequests
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer, IntakeGate

__all__ = [
    "build_knowledge_index",
    "build_knowledge_sync",
    "build_meeting_analysis",
    "build_meeting_record_index",
    "build_meeting_record_sync",
    "build_project_candidates",
    "meeting_queue_consumer",
]


def meeting_queue_consumer(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    execution: MeetingExecutionService,
    parse: Callable[[Mapping[str, Any]], MeetingAnalysisRequestDto],
    callback_target: Callable[[str], CallbackTarget | None],
    intake: IntakeGate,
    models: ModelRegistry,
    prompts: PromptSource,
) -> AnalysisQueueConsumer:
    return AnalysisQueueConsumer(
        partial(build_async_sqs_client, policies.analysis_queue),
        settings.runtime.analysis_queue_name,
        MeetingAnalysisQueueService(
            HttpMeetingAnalysisRequests(server, parse), execution, callback_target
        ),
        workers=settings.runtime.analysis_workers,
        event_type="MEETING_ANALYSIS_REQUESTED",
        additional_handlers={
            "NOTE_DELETION_RECONNECTION_REQUESTED": NoteReconnectionService(
                HttpNoteReconnectionRequests(server),
                LangChainNoteReconnector(policies.meeting_analysis, models, prompts),
                policies.meeting_analysis.run_timeout_seconds,
            ),
        },
        label="회의 분석",
        observer=QueueConsumerObserver(),
        queue_policy=policies.analysis_queue,
        intake=intake,
    )


def build_meeting_analysis(
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    index: TranscriptIndexWriter,
    projects: ProjectRelationTargets,
    embeddings: Embeddings,
    *,
    languages: Mapping[Language, tuple[Policies, PromptSource]] | None = None,
) -> MeetingExecutionService:
    observer = MeetingAnalysisObserver()
    runs = AnalysisRunObserver("meeting")
    call_limit = ModelCallCapacity(policies.meeting_analysis.agenda_summary.max_concurrency)
    generation: MeetingRegionGeneration
    if languages is None:
        generation = _build_generation(
            policies, registry, server, models, prompts, projects, embeddings, observer, call_limit
        )
    else:
        generation = ByLanguageMeetingGeneration(
            {
                language: _build_generation(
                    policy,
                    registry,
                    server,
                    models,
                    source,
                    projects,
                    embeddings,
                    observer,
                    call_limit,
                )
                for language, (policy, source) in languages.items()
            }
        )
    return MeetingExecutionService(
        registry.get(MeetingAnalysisRunDao),
        generation,
        AgendaIndexingNotifier(
            HttpMeetingResultNotifier(server, report_conflict=observer.report_callback_conflict),
            HttpNoteAgendas(server),
            registry.get(AgendaIndexDao),
        ),
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=TranscriptIndexingService(
            index,
            TiktokenMeasure(policies.gateway.embedding.model),
            policies.indexing.max_chunk_size,
        ),
        indexing_timeout_seconds=policies.indexing.timeout_seconds,
        lease_seconds=policies.meeting_analysis.lease_seconds,
        lease_renewal=policies.analysis_queue.lease_renewal,
        report_regions=observer.report_regions,
        report_release=observer.report_release,
        report_event=runs.report_event,
        report_renewal=runs.report_renewal,
    )


# 안건 확정·요약·관계 생성의 연결 순서를 한 곳에서 읽도록 함께 둡니다.
def _build_generation(
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    projects: ProjectRelationTargets,
    embeddings: Embeddings,
    observer: MeetingAnalysisObserver,
    call_limit: ModelCallCapacity,
) -> MeetingRegionGeneration:
    summary = SummaryPhrases.from_phrases(policies.phrases, policies.language)
    generator = LangChainMeetingGenerator(
        policies.meeting_analysis,
        models,
        prompts,
        summary=summary,
        call_limit=call_limit,
        phrases=policies.phrases,
    )
    agendas = AgendaRoute(
        LangGraphAgendaSummarizer(
            generator,
            policies.meeting_analysis.agenda_summary,
            MeetingAgendaSettlement(
                HttpNoteAgendas(server),
                LangChainAgendaSettler(
                    policies.agendas.final,
                    policies.agendas,
                    models,
                    prompts,
                    SettlePhrases.from_phrases(policies.phrases),
                    call_site="agenda-final",
                    references=UnknownReferenceObserver(),
                    call_limit=call_limit,
                    answer_reader=partial(to_summary_answer, language=policies.language),
                ),
                policies.agendas,
            ),
            policies.agendas.final_budget_seconds,
            summary=summary,
            call_limit=call_limit,
        ),
        observer.report_agenda_summary,
    )
    return LangGraphMeetingGeneration(
        MeetingGenerationService.from_policy(
            MeetingReadinessService(
                registry.get(MeetingProgressDao),
                policies.meeting_analysis.readiness_wait,
            ),
            policies.meeting_analysis,
            assignments=generator,
            projects=projects,
            agendas=agendas,
            linker=LangGraphMeetingLinker(
                generator,
                GatewayTextEmbedder(embeddings),
                policies.meeting_analysis.meeting_links,
                policies.meeting_analysis.agenda_summary.max_concurrency,
                report_failure=observer.report_link_failure,
            ),
        ),
        observer,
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


def build_knowledge_sync(
    settings: Settings,
    policies: Policies,
    index: ProjectKnowledgeRepository,
    server: httpx.AsyncClient,
) -> ProjectIndexSyncService:
    """지식 색인 따라잡기입니다. 회의 분석의 프로젝트 대비와 회의 승인 사건이 같이 씁니다."""
    return ProjectIndexSyncService(
        MeasuredProjectKnowledge(
            HttpProjectKnowledge(
                server, settings.server.internal_token.get_secret_value(), policies.server_reads
            ),
            KnowledgeReadObserver(),
        ),
        index,
        policies.meeting_analysis.project_candidates.index_conflict_attempts,
    )


def build_meeting_record_index(policies: Policies, registry: Registry) -> MeetingRecordDao:
    """회의록 항목 색인입니다(APP-1462). 회의 승인 사건이 채우고, 외부 에이전트 검색이 읽습니다."""
    return registry.get(
        MeetingRecordDao,
        embedding_batch=policies.meeting_analysis.project_candidates.index_embedding_batch,
    )


def build_meeting_record_sync(
    settings: Settings,
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
) -> MeetingRecordIndexSyncService:
    """회의록 항목 색인 따라잡기입니다. 판·충돌 정책은 지식 색인과 같은 값을 씁니다."""
    return MeetingRecordIndexSyncService(
        HttpMeetingRecords(
            server, settings.server.internal_token.get_secret_value(), policies.server_reads
        ),
        build_meeting_record_index(policies, registry),
        policies.meeting_analysis.project_candidates.index_conflict_attempts,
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
        build_knowledge_sync(settings, policies, index, server),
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
