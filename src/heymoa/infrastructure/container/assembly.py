"""서비스를 엮습니다. lane 별 단계로 나뉘기 전까지 한 자리에서 엮습니다."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.interfaces.chat_title import ChatTitleModel
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.turn_heartbeat import TurnHeartbeat
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.policies.runtime import ChatAdmissionPolicy, ChatDrainPolicy
from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.languages import ByLanguageContextClassifier
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.inputs.vectors import QueryVectors
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.container.adapters import (
    build_index,
    build_prompts,
    build_proposal_index,
    build_proposal_search,
    build_search,
)
from heymoa.infrastructure.container.analysis_lanes import (
    build_knowledge_index,
    build_meeting_analysis,
    build_meeting_record_index,
    build_project_candidates,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.connections import Connections
from heymoa.infrastructure.container.lanes import build_chat
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.call_recorder import ModelCallRecorder
from heymoa.infrastructure.llm.cost_tap import CostLedger
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.llm.web_search import GatewayWebSearch
from heymoa.infrastructure.observability.loop_lag import LoopLagObserver
from heymoa.infrastructure.observability.model_calls import ModelCallObserver
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.prompts.prompt_version_dao import PromptVersionDao
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.persistence.turn_heartbeat import ValkeyTurnHeartbeat
from heymoa.infrastructure.persistence.turn_stream import ValkeyTurnStream
from heymoa.infrastructure.policies.loading import Policies, load_languages
from heymoa.infrastructure.workers.loop_lag import LoopLagMonitor

__all__ = ["Assembly", "Shared", "assemble", "build_models", "build_shared", "policy_languages"]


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


def build_shared(
    settings: Settings, bundles: Mapping[Language, Policies], opened: Connections
) -> Shared:
    """프롬프트·모델·웹 검색·루프 지연 감시를 한 번씩 만듭니다."""
    policy = bundles[Language.KO]
    versions = opened.registry.get(PromptVersionDao)
    languages = {
        language: (
            bundle,
            build_prompts(
                versions, bundle.prompt_fallbacks, prefix="en:" if language is Language.EN else ""
            ),
        )
        for language, bundle in bundles.items()
    }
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
        checkpointer=opened.registry.get(PgCheckpointSaver),
        lag_monitor=LoopLagMonitor(
            settings.runtime.analysis_intake_max_loop_lag_seconds,
            report_lag=LoopLagObserver().report_lag,
        ),
    )


@dataclass(frozen=True, slots=True)
class Assembly:
    """`assemble()` 이 엮은 것입니다. 단계들이 여기서 서비스와 재료를 꺼내 씁니다.

    lane 별 단계로 나뉘면 없어집니다(APP-1638).
    """

    settings: Settings
    meeting_analysis: MeetingExecutionService
    chat: ChatMessageService
    context_classifier: ContextClassifier
    callback_origins: TrustedOrigins
    """어느 주소로 알려도 되는지입니다. 라우트가 접수 단계에서 이것으로 거릅니다."""

    turn_stream: TurnStream
    """턴 프레임이 쌓이는 자리입니다. `main` 이 여기에 wire 변환기를 붙여 `TurnRunService` 를 만듭니다."""

    turn_timeout_seconds: float
    """턴 하나의 상한입니다(`TurnLockPolicy.turn_timeout_seconds`). `TurnRunService` 가 이것으로 턴을 끊습니다."""

    chat_admission: ChatAdmissionPolicy
    """채팅 턴 상한과 거절입니다. `main` 이 `TurnRunService` 에 넘깁니다."""

    chat_drain: ChatDrainPolicy
    """종료 때 도는 턴을 기다리는 상한입니다. `main` 이 `TurnRunService` 에 넘깁니다."""
    turn_heartbeat: TurnHeartbeat
    prompts: PromptVersionService
    chat_titles: ChatTitleService
    internal_search: InternalSearchService
    """server 가 외부 에이전트 대신 부르는 검색입니다. 챗봇과 같은 검색 포트를 씁니다."""
    english_failures: Mapping[str, str] = field(default_factory=dict)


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


# 조립 순서를 한 자리에서 읽히게 두려고 쪼개지 않습니다.
def assemble(
    settings: Settings,
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
    checkpointer: BaseCheckpointSaver[str],
    prompts: PromptSource,
    tokenizer: TiktokenCodec,
    stream: valkey.Redis,
    models: ModelRegistry | None = None,
    *,
    embeddings: Embeddings,
    web: WebSearch | None = None,
    titles: ChatTitleModel,
    languages: Mapping[Language, tuple[Policies, PromptSource]] | None = None,
    webs: Mapping[Language, WebSearch] | None = None,
) -> Assembly:
    """서비스를 엮습니다. 테스트도 같은 조립 함수로 자원 공유를 검증합니다."""
    if languages is None:
        bundles = policy_languages(policies)
        versions = registry.get(PromptVersionDao)
        languages = {
            language: (
                bundle,
                prompts
                if language is policies.language
                else build_prompts(
                    versions,
                    bundle.prompt_fallbacks,
                    prefix="en:" if language is Language.EN else "",
                ),
            )
            for language, bundle in bundles.items()
        }
    models = models or build_models(settings, policies)
    search = build_search(registry)
    index = build_index(registry)
    proposals = build_proposal_search(registry)
    knowledge_index = build_knowledge_index(policies, registry)
    agendas = registry.get(AgendaIndexDao)
    return Assembly(
        settings=settings,
        meeting_analysis=build_meeting_analysis(
            policies,
            registry,
            server,
            models,
            prompts,
            index,
            build_project_candidates(settings, policies, registry, server),
            embeddings,
            languages=languages,
        ),
        chat=build_chat(
            settings,
            policies,
            stream,
            server,
            models,
            prompts,
            (search, proposals, knowledge_index),
            checkpointer,
            registry.get(PgTurnFence),
            web,
            agendas=agendas,
            languages=languages,
            webs=webs,
        ),
        context_classifier=ByLanguageContextClassifier(
            {
                language: build_live_context_classifier(
                    models,
                    source,
                    bundle.live.context,
                    build_proposal_index(policies, registry),
                    window_lines=bundle.live.max_context_segments,
                    phrases=LivePhrases.from_phrases(bundle.phrases),
                    tokenizer=tokenizer,
                    vectors=QueryVectors(embeddings),
                    retrieval=bundle.live.retrieval.model_dump(),
                    precision=bundle.live.precision_judge,
                )
                for language, (bundle, source) in languages.items()
            }
        ),
        callback_origins=TrustedOrigins.of(
            settings.server.callback_origins, settings.server.internal_token.get_secret_value()
        ),
        turn_stream=ValkeyTurnStream(
            stream, ttl_seconds=settings.stream.ttl_seconds, maxlen=settings.stream.maxlen
        ),
        turn_timeout_seconds=policies.turn_lock.turn_timeout_seconds,
        chat_admission=policies.chat_admission,
        chat_drain=policies.chat_drain,
        turn_heartbeat=ValkeyTurnHeartbeat(stream, policies.turn_lock.heartbeat),
        prompts=PromptVersionService(registry.get(PromptVersionDao)),
        chat_titles=ChatTitleService(titles),
        internal_search=InternalSearchService(
            search,
            proposals,
            agendas,
            knowledge_index,
            build_meeting_record_index(policies, registry),
            policies.internal_search,
        ),
        english_failures={
            key.removeprefix("code/chat/failure/"): text
            for key, text in languages[Language.EN][0].phrases.items()
            if key.startswith("code/chat/failure/")
        },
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
