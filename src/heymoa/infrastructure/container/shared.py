"""lane 들이 함께 쓰는 것을 한 번씩 만듭니다."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import httpx

from heymoa.application.interfaces.project_knowledge_index import ProjectKnowledgeRepository
from heymoa.application.interfaces.proposal_search import ProposalReader
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.application.services.meeting_record_index_sync_service import (
    MeetingRecordIndexSyncService,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.container.adapters import (
    build_index,
    build_prompts,
    build_proposal_search,
    build_search,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.connections import Connections
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.call_recorder import ModelCallRecorder
from heymoa.infrastructure.llm.cost_tap import CostLedger
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.llm.web_search import GatewayWebSearch
from heymoa.infrastructure.observability.loop_lag import LoopLagObserver
from heymoa.infrastructure.observability.model_calls import ModelCallObserver
from heymoa.infrastructure.observability.project_knowledge import (
    KnowledgeReadObserver,
    MeasuredProjectKnowledge,
)
from heymoa.infrastructure.observability.project_knowledge_index import (
    KnowledgeIndexObserver,
    MeasuredProjectKnowledgeIndex,
)
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.prompts.prompt_version_dao import PromptVersionDao
from heymoa.infrastructure.persistence.search import MeetingRecordDao, ProjectKnowledgeDao
from heymoa.infrastructure.persistence.search.transcript_index_dao import TranscriptIndexDao
from heymoa.infrastructure.policies.loading import Policies, load_languages
from heymoa.infrastructure.server.meeting_records import HttpMeetingRecords
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.workers.loop_lag import LoopLagMonitor

__all__ = [
    "Shared",
    "build_knowledge_index",
    "build_knowledge_sync",
    "build_meeting_record_index",
    "build_meeting_record_sync",
    "build_models",
    "build_shared",
    "policy_languages",
]


@dataclass(frozen=True, slots=True)
class Shared:
    """lane 들이 함께 쓰는 것입니다."""

    languages: Mapping[Language, tuple[Policies, PromptSource]]
    prompts: PromptSource
    tokenizer: TiktokenCodec
    models: ModelRegistry
    webs: Mapping[Language, WebSearch]
    checkpointer: PgCheckpointSaver
    lag_monitor: LoopLagMonitor
    index: TranscriptIndexDao
    search: TranscriptReader
    proposals: ProposalReader
    knowledge_index: MeasuredProjectKnowledgeIndex
    agendas: AgendaIndexDao
    prompt_versions: PromptVersionService
    internal_search: InternalSearchService
    """server 가 외부 에이전트 대신 부르는 검색입니다. 챗봇과 같은 검색 포트를 씁니다."""


def build_shared(
    settings: Settings, bundles: Mapping[Language, Policies], opened: Connections
) -> Shared:
    """여러 lane 이 쓰는 것을 한 번씩 만듭니다. 언어별 묶음을 만드는 자리는 여기 하나입니다."""
    policy = bundles[Language.KO]
    registry = opened.registry
    versions = registry.get(PromptVersionDao)
    languages = {
        language: (
            bundle,
            build_prompts(
                versions, bundle.prompt_fallbacks, prefix="en:" if language is Language.EN else ""
            ),
        )
        for language, bundle in bundles.items()
    }
    search = build_search(registry)
    proposals = build_proposal_search(registry)
    knowledge_index = build_knowledge_index(policy, registry)
    agendas = registry.get(AgendaIndexDao)
    return Shared(
        languages=languages,
        prompts=languages[Language.KO][1],
        tokenizer=TiktokenCodec(),
        models=build_models(settings, policy, opened.model_http, opened.cost_ledger),
        webs={
            language: GatewayWebSearch(
                opened.web_http,
                bundle.chat.web_search,
                base_url=settings.llm.base_url,
                api_key=settings.llm.api_key.get_secret_value(),
                prompts=source,
                providers=bundle.gateway.allowed_providers,
            )
            for language, (bundle, source) in languages.items()
        },
        checkpointer=registry.get(PgCheckpointSaver),
        lag_monitor=LoopLagMonitor(
            settings.meeting_analysis.intake_max_loop_lag_seconds,
            report_lag=LoopLagObserver().report_lag,
        ),
        index=build_index(registry),
        search=search,
        proposals=proposals,
        knowledge_index=knowledge_index,
        agendas=agendas,
        prompt_versions=PromptVersionService(versions),
        internal_search=InternalSearchService(
            search,
            proposals,
            agendas,
            knowledge_index,
            build_meeting_record_index(policy, registry),
            policy.internal_search,
        ),
    )


def build_models(
    settings: Settings,
    policies: Policies,
    http_client: httpx.AsyncClient | None = None,
    ledger: CostLedger | None = None,
) -> ModelRegistry:
    """모델 게이트웨이 한 벌입니다. 실시간 lane 의 관계 판정도 같은 벌을 씁니다.

    운영 조립은 실비를 읽는 클라이언트와 그 장부를 넘깁니다. 조립 검증 테스트는 안 넘겨 LangChain 기본으로 돕니다.
    """
    return ModelRegistry(
        settings.llm.api_key.get_secret_value(),
        settings.llm.base_url,
        timeout_seconds=policies.gateway.request_timeout_seconds,
        providers=policies.gateway.allowed_providers,
        callbacks=(ModelCallRecorder(ModelCallObserver(), ledger),),
        http_client=http_client,
    )


def policy_languages(
    policies: Policies | None, path: Path | None = None
) -> dict[Language, Policies]:
    packaged = load_languages(path if policies is None else None)
    if policies is None:
        return packaged
    return {
        language: policies
        if language is policies.language
        else replace(
            policies,
            language=language,
            prompt_fallbacks=bundle.prompt_fallbacks,
            phrases=bundle.phrases,
            chat=policies.chat.model_copy(update={"progress": bundle.chat.progress}),
        )
        for language, bundle in packaged.items()
    }


def build_knowledge_index(policies: Policies, registry: Registry) -> MeasuredProjectKnowledgeIndex:
    """승인 항목 색인입니다. 회의 분석의 프로젝트 대비가 채우고, 채팅의 승인 지식 한 걸음이 읽습니다."""
    return MeasuredProjectKnowledgeIndex(
        registry.create(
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
    return registry.create(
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
