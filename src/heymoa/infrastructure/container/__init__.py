"""조립 루트. **여기만 모든 구현을 압니다.**

지키는 것 둘입니다. **엮기만 하고 판단은 안 합니다** — 무엇을 고를지는 `.env`와 yml이
정합니다. **수명이 `container()` 하나입니다** — 여는 자리가 하나여야 닫는 자리도 하나고,
흩어지면 종료 때 새는 것이 생깁니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Coroutine, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any, Protocol

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.interfaces.chat_title import ChatTitleModel
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.turn_heartbeat import TurnHeartbeat
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.policies.runtime import ChatAdmissionPolicy, ChatDrainPolicy
from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.failure_sites import failure_where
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
from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.adapters import (
    build_embeddings_source,
    build_gateway_client,
    build_host_of,
    build_index,
    build_prompts,
    build_proposal_index,
    build_proposal_search,
    build_search,
    build_server_client,
)
from heymoa.infrastructure.container.analysis_lanes import (
    build_knowledge_index,
    build_meeting_analysis,
    build_meeting_record_index,
    build_project_candidates,
    meeting_queue_consumer,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.lanes import build_chat, deleted_note_sweep, queue_consumer
from heymoa.infrastructure.container.live_lanes import (
    LiveNudges,
    build_judge_client,
    live_dispatch,
    live_index,
    live_link,
)
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.call_recorder import ModelCallRecorder
from heymoa.infrastructure.llm.chat_title import GatewayChatTitles
from heymoa.infrastructure.llm.cost_tap import CostLedger, build_gateway_http_client
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.startup import (
    HttpGatewayEndpoints,
    verify_embeddings,
    verify_gateway,
)
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.llm.web_search import GatewayWebSearch
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.observability.loop_lag import LoopLagObserver
from heymoa.infrastructure.observability.model_calls import ModelCallObserver
from heymoa.infrastructure.observability.tasks import report_task_exit
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.prompts.prompt_version_dao import PromptVersionDao
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.persistence.turn_heartbeat import ValkeyTurnHeartbeat
from heymoa.infrastructure.persistence.turn_stream import ValkeyTurnStream
from heymoa.infrastructure.persistence.valkey import create_valkey
from heymoa.infrastructure.policies.loading import Policies, load_languages
from heymoa.infrastructure.workers.loop_lag import LoopLagMonitor
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

__all__ = ["Container", "Settings", "assemble", "container"]

type MeetingRequestParser = Callable[[Mapping[str, Any], TrustedOrigins], MeetingAnalysisRequestDto]

logger = logging.getLogger(__name__)


class _Worker(Protocol):
    async def run(self) -> None: ...


@dataclass(frozen=True, slots=True)
class Container:
    """presentation이 꺼내 쓰는 것입니다. **서비스뿐입니다.**

    자원(연결 풀·클라이언트)을 안 담습니다. 담으면 라우트가 그것을 꺼내 쓰기 시작하고
    수명이 다시 흩어집니다.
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

    stop_intake: Callable[[], None] = lambda: None
    """분석 큐들에서 새 메시지를 더 받지 않게 합니다. 분석 큐가 꺼져 있으면 할 일이 없습니다."""


@asynccontextmanager
async def container(
    settings: Settings | None = None,
    policies: Policies | None = None,
    *,
    meeting_request: MeetingRequestParser | None = None,
) -> AsyncGenerator[Container]:
    """자원을 열고 서비스를 엮고, 나갈 때 역순으로 닫습니다.

    FastAPI `lifespan`이 이것을 씁니다. 테스트도 같은 자리를 씁니다.

    `policies`를 주면 그것으로 돕니다. 계측 스크립트가 한 축만 바꿔 돌리는 자리입니다.

    `meeting_request` 는 분석 큐가 되물은 본문을 읽는 웹 표면의 스키마입니다. 진입점이 넘깁니다.
    """
    resolved = settings or Settings.from_env()
    bundles = _policy_languages(policies, resolved.runtime.policy_manifest_path)
    policy = bundles[Language.KO]
    # 로그 설정은 여기서 하지 않습니다. 이 함수는 lifespan에서 열리는데 그때는 uvicorn이
    # 이미 기동 로그를 찍었습니다. 진입점이 import 시점에 겁니다 (`presentation/app.py`).
    database = TransactionRunner(
        create_engine(resolved.database.url, echo=resolved.database.echo), OtelTransactionMetrics()
    )
    server = build_server_client(resolved.server)
    # 임베딩·판정·웹 검색 요청은 벌마다 풀을 만들어서, 여기서 한 벌씩 만들고 아래에서 닫습니다.
    embedding_http, embedding_sync_http = httpx.AsyncClient(), httpx.Client()
    embeddings = build_embeddings_source(
        resolved, policy, http=embedding_http, sync_http=embedding_sync_http
    )
    # DB 관문과 임베딩 원천은 하나씩입니다. 저장소는 이 둘을 어노테이션(`Annotated[…, Inject]`)으로 받습니다.
    registry = Registry()
    registry.singleton(TransactionRunner, database)
    registry.singleton(Embeddings, embeddings)
    judge_http = build_judge_client(resolved, policy)
    web_http = httpx.AsyncClient()
    cost_ledger = CostLedger()
    model_http = build_gateway_http_client(
        resolved.llm.base_url, policy.gateway.request_timeout_seconds, cost_ledger
    )
    stream = create_valkey(resolved.stream)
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
    prompts = languages[Language.KO][1]
    live: tuple[asyncio.Task[None], ...] = ()
    queue: asyncio.Task[None] | None = None
    sweep: asyncio.Task[None] | None = None
    consumers: list[tuple[AnalysisQueueConsumer, asyncio.Task[None]]] = []
    # 모든 lane 이 한 루프를 나눠 쓰므로 루프 지연은 어느 배포에서나 잽니다. 분석 큐 받기도 이것을 봅니다.
    lag_monitor = LoopLagMonitor(
        resolved.runtime.analysis_intake_max_loop_lag_seconds,
        report_lag=LoopLagObserver().report_lag,
    )
    lag = _spawn(lag_monitor.run(), "loop-lag")
    try:
        checkpointer = registry.get(PgCheckpointSaver)
        logger.info("조립을 마쳤습니다: db=%s", build_host_of(resolved.database.url))
        tokenizer = TiktokenCodec()
        await _verify_standard(resolved, policy, embeddings)
        models = build_models(resolved, policy, model_http, cost_ledger)
        webs = {
            language: GatewayWebSearch(
                web_http,
                bundle.chat.web_search,
                base_url=resolved.llm.base_url,
                api_key=resolved.llm.api_key.get_secret_value(),
                prompts=source,
                providers=bundle.gateway.allowed_providers,
            )
            for language, (bundle, source) in languages.items()
        }
        assembled = assemble(
            resolved,
            policy,
            registry,
            server,
            checkpointer,
            prompts,
            tokenizer,
            stream,
            models,
            embeddings=embeddings,
            languages=languages,
            webs=webs,
            web=webs[Language.KO],
            titles=GatewayChatTitles(
                web_http,
                policy.chat.title,
                base_url=resolved.llm.base_url,
                api_key=resolved.llm.api_key.get_secret_value(),
                prompts=prompts,
                providers=policy.gateway.allowed_providers,
            ),
        )

        def live_workers() -> list[tuple[_Worker, str]]:
            nudges = LiveNudges()
            dispatch = live_dispatch(
                resolved,
                policy,
                server,
                assembled.context_classifier,
                tokenizer,
                registry=registry,
                judge_client=judge_http,
                nudges=nudges,
            )
            indexer = live_index(policy, server, registry=registry, nudges=nudges)
            link = live_link(
                resolved,
                policy,
                server,
                models,
                prompts,
                checkpointer,
                registry=registry,
                nudges=nudges,
                languages=languages,
            )
            return [
                (dispatch, "live-dispatch"),
                (indexer, "live-index"),
                (link, "live-link"),
            ]

        live = _start_live_lane(resolved.runtime, live_workers)
        if resolved.runtime.queue_consumer_enabled:
            queue = _spawn(queue_consumer(resolved, policy, registry, server).run(), "queue")
            sweep = _spawn(deleted_note_sweep(registry).run(), "deleted-note-sweep")
        origins = assembled.callback_origins
        if resolved.runtime.analysis_consumer_enabled:
            if meeting_request is None:
                raise ValueError("분석 큐를 켜려면 요청 스키마가 필요합니다")
            parse_meeting = meeting_request
            meeting = meeting_queue_consumer(
                resolved,
                policy,
                server,
                assembled.meeting_analysis,
                lambda body: parse_meeting(body, origins),
                origins.target_for,
                lag_monitor,
                models,
                prompts,
            )
            consumers.append((meeting, _spawn_consumer(meeting, "analysis-queue")))
        if consumers:
            assembled = replace(assembled, stop_intake=partial(_stop_intake, consumers))
        yield assembled
    finally:
        await _stop_workers(consumers, *live, queue, sweep, lag)
        await server.aclose()
        await embedding_http.aclose()
        await web_http.aclose()
        await model_http.aclose()
        embedding_sync_http.close()  # noqa: ASYNC212 — 요청을 안 보낸 풀이라 닫을 연결이 없습니다
        if judge_http is not None:
            await judge_http.aclose()
        # 도는 턴은 lifespan 이 여기 오기 전에 드레인했습니다. 남은 것이 없어야 닫습니다.
        await stream.aclose()
        database.engine.dispose()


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


def _start_live_lane(
    settings: RuntimeSettings, factory: Callable[[], Sequence[tuple[_Worker, str]]]
) -> tuple[asyncio.Task[None], ...]:
    """실시간 lane 이 꺼져 있으면 색인 작업도 관계 흐름도 안 돕니다 — 그것을 읽는 쪽이 없습니다."""
    if not settings.live_context_enabled:
        return ()
    return tuple(_spawn(worker.run(), name) for worker, name in factory())


def _spawn(
    work: Coroutine[Any, Any, None],
    name: str,
    *,
    stop_requested: Callable[[], bool] = lambda: False,
) -> asyncio.Task[None]:
    """백그라운드 작업을 띄우고, 죽으면 종료를 기다리지 않고 그 순간 한 줄을 남깁니다."""
    task = asyncio.create_task(work, name=name)
    task.add_done_callback(partial(report_task_exit, stop_requested=stop_requested))
    return task


def _spawn_consumer(consumer: AnalysisQueueConsumer, name: str) -> asyncio.Task[None]:
    return _spawn(consumer.run(), name, stop_requested=consumer.is_stopped)


def _stop_intake(consumers: Sequence[tuple[AnalysisQueueConsumer, asyncio.Task[None]]]) -> None:
    for consumer, _ in consumers:
        consumer.stop()


async def _stop_workers(
    consumers: Sequence[tuple[AnalysisQueueConsumer, asyncio.Task[None]]],
    *tasks: asyncio.Task[None] | None,
) -> None:
    """분석 큐는 취소하지 않고 멈춘 뒤 끝나길 기다립니다. 상한은 소비자가 갖습니다.

    lifespan 의 턴 드레인은 채팅만 기다려서, 여기서 곧바로 취소하면 LLM 생성 중인 분석이 끊겨
    재배달로 처음부터 다시 돕니다. 나머지는 그동안 끕니다.
    """
    analyses = [analysis for _, analysis in consumers]
    if not analyses:
        await _stop_background(*tasks)
        return
    _stop_intake(consumers)
    await asyncio.gather(asyncio.wait(analyses), _stop_background(*tasks))
    await _stop_background(*analyses)


async def _stop_background(*tasks: asyncio.Task[None] | None) -> None:
    for task in tasks:
        if task is None:
            continue
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as error:  # noqa: BLE001 — 죽은 순간 `report_task_exit` 가 이미 ERROR 로 남겼습니다
            logger.debug(
                "background task 종료를 회수했습니다: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )


async def _verify_standard(settings: Settings, policies: Policies, embeddings: Embeddings) -> None:
    """설정이 게이트웨이와 맞는지 봅니다. 어긋나면 여기서 기동이 끝납니다.

    첫 회의에서 드러나면 그때는 이미 사용자가 기다리고 있습니다.
    """
    async with build_gateway_client(settings, policies) as client:
        await verify_gateway(policies.call_sites(), policies.gateway, HttpGatewayEndpoints(client))
    await verify_embeddings(embeddings)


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
) -> Container:
    """서비스를 엮습니다. 테스트도 같은 조립 함수로 자원 공유를 검증합니다."""
    if languages is None:
        bundles = _policy_languages(policies)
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
    return Container(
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


def _policy_languages(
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
