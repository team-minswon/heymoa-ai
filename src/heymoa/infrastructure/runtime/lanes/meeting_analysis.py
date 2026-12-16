"""회의 분석 lane 입니다. 큐 소비자부터 실행 · 생성 · 결과 통지까지 만듭니다."""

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
from heymoa.application.interfaces.search.transcript_search import TranscriptIndexWriter
from heymoa.application.policies.callback import CallbackTarget, TrustedOrigins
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
from heymoa.application.services.note_reconnection import NoteReconnectionService
from heymoa.application.services.project_analysis.project_candidate_service import (
    ProjectCandidateService,
)
from heymoa.application.services.transcript_indexing_service import TranscriptIndexingService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases, to_summary_answer
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.analysis.agenda_graph import (
    LangGraphAgendaSummarizer,
)
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.note_reconnection import LangChainNoteReconnector
from heymoa.infrastructure.agent.languages import ByLanguageMeetingGeneration
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts.source import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.analysis.meeting_analysis import MeetingAnalysisObserver
from heymoa.infrastructure.observability.analysis.project_candidates import (
    ProjectCandidatesObserver,
)
from heymoa.infrastructure.observability.analysis.runs import AnalysisRunObserver
from heymoa.infrastructure.observability.knowledge.graph import (
    MeasuredGraphTraverser,
    TraversalObserver,
)
from heymoa.infrastructure.observability.knowledge.project_knowledge_index import (
    MeasuredProjectKnowledgeIndex,
)
from heymoa.infrastructure.observability.model.references import UnknownReferenceObserver
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.live.meeting_progress_dao import MeetingProgressDao
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases
from heymoa.infrastructure.runtime.adapters import build_async_sqs_client
from heymoa.infrastructure.runtime.config import Settings
from heymoa.infrastructure.runtime.lanes import Lane, LaneParts
from heymoa.infrastructure.runtime.shared import build_knowledge_sync
from heymoa.infrastructure.runtime.workers import WorkerSupervisor
from heymoa.infrastructure.server.agendas import HttpNoteAgendas
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.meeting_notifier import HttpMeetingResultNotifier
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests
from heymoa.infrastructure.server.note_reconnections import HttpNoteReconnectionRequests
from heymoa.infrastructure.workers.queue.analysis import AnalysisQueueConsumer, IntakeGate
from heymoa.infrastructure.workers.queue_events import (
    parse_meeting_analysis_requested,
    parse_note_reconnection_requested,
    subscribe,
)

__all__ = [
    "MeetingAnalysisLane",
    "MeetingRequestParser",
    "build_meeting_analysis",
    "build_project_candidates",
    "meeting_queue_consumer",
]

type MeetingRequestParser = Callable[[Mapping[str, Any], TrustedOrigins], MeetingAnalysisRequestDto]


class MeetingAnalysisLane(Lane):
    name = "meeting_analysis"

    def __init__(self, parse: MeetingRequestParser) -> None:
        """회의 분석 lane 을 준비합니다.

        Args:
            parse: 웹 표면의 요청 스키마입니다. 진입점이 넘깁니다.
        """
        self._parse = parse

    def build(self, parts: LaneParts, workers: WorkerSupervisor) -> None:
        settings, policy, opened, shared = parts.settings, parts.policy, parts.opened, parts.shared
        origins = TrustedOrigins.of(
            settings.server.callback_origins, settings.server.internal_token.get_secret_value()
        )
        execution = build_meeting_analysis(
            policy,
            opened.registry,
            opened.server,
            shared.models,
            shared.index,
            build_project_candidates(settings, policy, opened.server, shared.knowledge_index),
            opened.embeddings,
            languages=shared.languages,
        )
        parse = self._parse
        consumer = meeting_queue_consumer(
            settings,
            policy,
            opened.server,
            execution,
            lambda body: parse(body, origins),
            origins.target_for,
            shared.lag_monitor,
            shared.models,
            shared.prompts,
        )
        workers.add_draining(consumer, "analysis-queue")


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
        partial(build_async_sqs_client, settings.aws.region, policies.analysis_queue),
        settings.meeting_analysis.queue_name,
        subscribe(
            parse_meeting_analysis_requested,
            MeetingAnalysisQueueService(
                HttpMeetingAnalysisRequests(server, parse), execution, callback_target
            ),
        ),
        workers=settings.meeting_analysis.workers,
        event_type="MEETING_ANALYSIS_REQUESTED",
        additional_handlers={
            "NOTE_DELETION_RECONNECTION_REQUESTED": subscribe(
                parse_note_reconnection_requested,
                NoteReconnectionService(
                    HttpNoteReconnectionRequests(server),
                    LangChainNoteReconnector(policies.meeting_analysis, models, prompts),
                    policies.meeting_analysis.run_timeout_seconds,
                ),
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
    index: TranscriptIndexWriter,
    projects: ProjectRelationTargets,
    embeddings: Embeddings,
    *,
    languages: Mapping[Language, tuple[Policies, PromptSource]],
) -> MeetingExecutionService:
    """회의 분석 서비스를 만듭니다. 생성은 언어마다 한 벌이고, 실행 · 통지 · 색인은 하나입니다."""
    observer = MeetingAnalysisObserver()
    runs = AnalysisRunObserver("meeting")
    call_limit = ModelCallCapacity(policies.meeting_analysis.agenda_summary.max_concurrency)
    generation = ByLanguageMeetingGeneration(
        {
            language: _build_generation(
                policy, registry, server, models, source, projects, embeddings, observer, call_limit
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
    """안건 확정 · 요약 · 관계 생성을 이어 생성기를 만듭니다."""
    summary = SummaryPhrases.from_phrases(policies.phrases, policies.language)
    meeting = build_meeting_models(
        policies.meeting_analysis,
        models,
        prompts,
        summary=summary,
        call_limit=call_limit,
        phrases=policies.phrases,
    )
    agendas = AgendaRoute(
        LangGraphAgendaSummarizer(
            meeting.prose,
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
            assignments=meeting.assignments,
            projects=projects,
            agendas=agendas,
            linker=LangGraphMeetingLinker(
                meeting.links,
                GatewayTextEmbedder(embeddings),
                policies.meeting_analysis.meeting_links,
                policies.meeting_analysis.agenda_summary.max_concurrency,
                report_failure=observer.report_link_failure,
            ),
        ),
        observer,
    )


def build_project_candidates(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    index: MeasuredProjectKnowledgeIndex,
) -> ProjectCandidateService:
    policy = policies.meeting_analysis.project_candidates
    return ProjectCandidateService(
        build_knowledge_sync(settings, policies, index, server),
        index,
        MeasuredGraphTraverser(
            GraphRetriever(
                HttpKnowledgeGraph(server, policies.server_reads), policies.knowledge_graph
            ),
            TraversalObserver(),
        ),
        policy,
        ProjectCandidatesObserver(),
    )
