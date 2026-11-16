"""조립 루트. **여기만 모든 구현을 압니다.**

지키는 것 둘입니다. **엮기만 하고 판단은 안 합니다** — 무엇을 고를지는 `.env`와 yml이
정합니다. **수명이 `container()` 하나입니다** — 여는 자리가 하나여야 닫는 자리도 하나고,
흩어지면 종료 때 새는 것이 생깁니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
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
from heymoa.application.services.chat.turn_run_service import TurnRunService, Wire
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
from heymoa.infrastructure.observability.chat_turns import ChatTurnObserver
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

__all__ = ["Assembly", "Runtime", "Settings", "Stage", "WebServices", "assemble", "container"]

type MeetingRequestParser = Callable[[Mapping[str, Any], TrustedOrigins], MeetingAnalysisRequestDto]

logger = logging.getLogger(__name__)


class _Worker(Protocol):
    async def run(self) -> None: ...


@dataclass(frozen=True, slots=True)
class WebServices:
    """웹이 쓰는 서비스입니다. 진입점이 presentation 의 `Services` 로 옮겨 담습니다.

    자원(연결 풀·클라이언트)을 안 담습니다. 담으면 라우트가 그것을 꺼내 쓰기 시작하고
    수명이 다시 흩어집니다.
    """

    chat: ChatMessageService
    turns: TurnRunService
    prompts: PromptVersionService
    chat_titles: ChatTitleService
    internal_search: InternalSearchService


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


type Stage = Callable[[], AbstractAsyncContextManager[None]]
"""기동 때 열고 종료 때 닫는 한 단계입니다. 단계는 목록 순서대로 열리고 역순으로 닫힙니다."""


@asynccontextmanager
async def container(
    settings: Settings | None = None,
    policies: Policies | None = None,
    *,
    turn_entry: Wire,
    meeting_request: MeetingRequestParser | None = None,
) -> AsyncGenerator[WebServices]:
    """단계를 순서대로 열고, 나갈 때 역순으로 닫습니다. 웹 앱 없이 서비스를 쓰는 스크립트의 자리입니다.

    `policies`를 주면 그것으로 돕니다. 계측 스크립트가 한 축만 바꿔 돌리는 자리입니다.
    """
    runtime = Runtime(
        settings or Settings.from_env(),
        policies,
        turn_entry=turn_entry,
        meeting_request=meeting_request,
    )
    async with AsyncExitStack() as stack:
        for stage in runtime.stages:
            await stack.enter_async_context(stage())
        yield runtime.web


class Runtime:
    """기동과 종료를 순서 있는 단계로 나눕니다. 단계끼리 넘기는 것은 이 객체가 듭니다.

    로그 설정은 여기서 하지 않습니다. 단계는 lifespan 에서 열리는데 그때는 uvicorn 이 이미
    기동 로그를 찍었습니다. 진입점(`heymoa/main.py`)이 import 시점에 겁니다.
    """

    def __init__(
        self,
        settings: Settings,
        policies: Policies | None = None,
        *,
        turn_entry: Wire,
        meeting_request: MeetingRequestParser | None = None,
    ) -> None:
        """`turn_entry` 는 턴 사건을 스트림 엔트리로 바꾸는 웹 표면의 변환기이고, `meeting_request` 는
        분석 큐가 되물은 본문을 읽는 웹 표면의 스키마입니다. 둘 다 진입점이 넘깁니다."""
        self._settings = settings
        self._policies = policies
        self._turn_entry = turn_entry
        self._meeting_request = meeting_request
        self._live_workers: Callable[[], Sequence[tuple[_Worker, str]]] = list
        self._queue: _Worker | None = None
        self._sweep: _Worker | None = None
        self._consumers: list[AnalysisQueueConsumer] = []

    @property
    def stages(self) -> tuple[Stage, ...]:
        return (
            self.secrets,
            self.connections,
            self.checks,
            self.shared,
            self.services,
            self.chat,
            self.meeting_analysis,
            self.live,
            self.deletion,
            self.workers,
        )

    @asynccontextmanager
    async def secrets(self) -> AsyncIterator[None]:
        """설정과 언어별 정책을 읽습니다."""
        self._bundles = _policy_languages(
            self._policies, self._settings.runtime.policy_manifest_path
        )
        self._policy = self._bundles[Language.KO]
        yield

    @asynccontextmanager
    async def connections(self) -> AsyncIterator[None]:
        """외부 의존성을 열고, 닫을 때 연 순서대로 닫습니다.

        임베딩·판정·웹 검색 요청은 벌마다 풀을 만들어서 여기서 한 벌씩 엽니다. DB 관문과 임베딩
        원천은 레지스트리에 하나씩 두고, 저장소는 이 둘을 `Annotated[…, Inject]` 로 받습니다.
        """
        settings, policy = self._settings, self._policy
        database = TransactionRunner(
            create_engine(settings.database.url, echo=settings.database.echo),
            OtelTransactionMetrics(),
        )
        self._server = build_server_client(settings.server)
        embedding_http, embedding_sync_http = httpx.AsyncClient(), httpx.Client()
        self._embeddings = build_embeddings_source(
            settings, policy, http=embedding_http, sync_http=embedding_sync_http
        )
        self._registry = Registry()
        self._registry.singleton(TransactionRunner, database)
        self._registry.singleton(Embeddings, self._embeddings)
        self._judge_http = build_judge_client(settings, policy)
        self._web_http = httpx.AsyncClient()
        self._cost_ledger = CostLedger()
        self._model_http = build_gateway_http_client(
            settings.llm.base_url, policy.gateway.request_timeout_seconds, self._cost_ledger
        )
        self._stream = create_valkey(settings.stream)
        try:
            yield
        finally:
            await self._server.aclose()
            await embedding_http.aclose()
            await self._web_http.aclose()
            await self._model_http.aclose()
            embedding_sync_http.close()  # noqa: ASYNC212
            if self._judge_http is not None:
                await self._judge_http.aclose()
            await self._stream.aclose()
            database.engine.dispose()

    @asynccontextmanager
    async def checks(self) -> AsyncIterator[None]:
        """설정이 게이트웨이와 맞는지 봅니다. 어긋나면 여기서 기동이 끝납니다."""
        self._checkpointer = self._registry.get(PgCheckpointSaver)
        logger.info("조립을 마쳤습니다: db=%s", build_host_of(self._settings.database.url))
        await _verify_standard(self._settings, self._policy, self._embeddings)
        yield

    @asynccontextmanager
    async def shared(self) -> AsyncIterator[None]:
        """lane 들이 함께 쓰는 프롬프트·모델·웹 검색을 한 번씩 만듭니다."""
        settings, policy = self._settings, self._policy
        versions = self._registry.get(PromptVersionDao)
        self._languages = {
            language: (
                bundle,
                build_prompts(
                    versions,
                    bundle.prompt_fallbacks,
                    prefix="en:" if language is Language.EN else "",
                ),
            )
            for language, bundle in self._bundles.items()
        }
        self._prompts = self._languages[Language.KO][1]
        self._tokenizer = TiktokenCodec()
        self._models = build_models(settings, policy, self._model_http, self._cost_ledger)
        self._webs: dict[Language, WebSearch] = {
            language: GatewayWebSearch(
                self._web_http,
                bundle.chat.web_search,
                base_url=settings.llm.base_url,
                api_key=settings.llm.api_key.get_secret_value(),
                prompts=source,
                providers=bundle.gateway.allowed_providers,
            )
            for language, (bundle, source) in self._languages.items()
        }
        self._lag_monitor = LoopLagMonitor(
            settings.runtime.analysis_intake_max_loop_lag_seconds,
            report_lag=LoopLagObserver().report_lag,
        )
        yield

    @asynccontextmanager
    async def services(self) -> AsyncIterator[None]:
        """웹과 워커가 쓰는 서비스를 엮습니다. lane 별로 나누기 전까지 한 자리에서 엮습니다."""
        settings, policy = self._settings, self._policy
        self.assembled = assemble(
            settings,
            policy,
            self._registry,
            self._server,
            self._checkpointer,
            self._prompts,
            self._tokenizer,
            self._stream,
            self._models,
            embeddings=self._embeddings,
            languages=self._languages,
            webs=self._webs,
            web=self._webs[Language.KO],
            titles=GatewayChatTitles(
                self._web_http,
                policy.chat.title,
                base_url=settings.llm.base_url,
                api_key=settings.llm.api_key.get_secret_value(),
                prompts=self._prompts,
                providers=policy.gateway.allowed_providers,
            ),
        )
        yield

    @property
    def web(self) -> WebServices:
        assembled = self.assembled
        return WebServices(
            chat=assembled.chat,
            turns=self._turns,
            prompts=assembled.prompts,
            chat_titles=assembled.chat_titles,
            internal_search=assembled.internal_search,
        )

    @asynccontextmanager
    async def chat(self) -> AsyncIterator[None]:
        """채팅 턴을 백그라운드로 돌리는 실행기를 만듭니다. 취소 감시와 드레인은 `workers` 단계입니다."""
        assembled = self.assembled
        admission, drain = assembled.chat_admission, assembled.chat_drain
        self._turns = TurnRunService(
            assembled.turn_stream,
            self._turn_entry,
            turn_timeout_seconds=assembled.turn_timeout_seconds,
            sweep_seconds=self._settings.stream.cancel_sweep_seconds,
            capacity=admission.max_running_turns,
            admission_wait=admission.wait_seconds,
            retry_after=admission.retry_after_seconds,
            drain_seconds=drain.seconds,
            drain_settle_seconds=drain.settle_seconds,
            observer=ChatTurnObserver(),
            heartbeat=assembled.turn_heartbeat,
            english_failures=assembled.english_failures,
        )
        yield

    @asynccontextmanager
    async def meeting_analysis(self) -> AsyncIterator[None]:
        """분석 큐 소비자를 만듭니다. 띄우는 것은 `workers` 단계입니다."""
        if not self._settings.runtime.analysis_consumer_enabled:
            yield
            return
        if self._meeting_request is None:
            raise ValueError("분석 큐를 켜려면 요청 스키마가 필요합니다")
        parse_meeting = self._meeting_request
        origins = self.assembled.callback_origins
        self._consumers.append(
            meeting_queue_consumer(
                self._settings,
                self._policy,
                self._server,
                self.assembled.meeting_analysis,
                lambda body: parse_meeting(body, origins),
                origins.target_for,
                self._lag_monitor,
                self._models,
                self._prompts,
            )
        )
        yield

    @asynccontextmanager
    async def live(self) -> AsyncIterator[None]:
        """실시간 lane 워커 셋을 만드는 법을 정합니다. 꺼져 있으면 `workers` 단계가 부르지 않습니다."""
        self._live_workers = self._build_live_workers
        yield

    def _build_live_workers(self) -> list[tuple[_Worker, str]]:
        settings, policy, server, registry = (
            self._settings,
            self._policy,
            self._server,
            self._registry,
        )
        nudges = LiveNudges()
        dispatch = live_dispatch(
            settings,
            policy,
            server,
            self.assembled.context_classifier,
            self._tokenizer,
            registry=registry,
            judge_client=self._judge_http,
            nudges=nudges,
        )
        indexer = live_index(policy, server, registry=registry, nudges=nudges)
        link = live_link(
            settings,
            policy,
            server,
            self._models,
            self._prompts,
            self._checkpointer,
            registry=registry,
            nudges=nudges,
            languages=self._languages,
        )
        return [(dispatch, "live-dispatch"), (indexer, "live-index"), (link, "live-link")]

    @asynccontextmanager
    async def deletion(self) -> AsyncIterator[None]:
        """일반 큐 소비자와 삭제 노트 sweep 을 만듭니다."""
        if self._settings.runtime.queue_consumer_enabled:
            self._queue = queue_consumer(self._settings, self._policy, self._registry, self._server)
            self._sweep = deleted_note_sweep(self._registry)
        yield

    @asynccontextmanager
    async def workers(self) -> AsyncIterator[None]:
        """만든 워커를 띄우고, 닫을 때 받기 중단 → 턴 드레인 → 취소 감시 해제 → 워커 정리 순서로 멈춥니다.

        uvicorn 이 리스닝 소켓을 닫은 뒤라 새 요청은 없습니다. 드레인하는 동안 큐에서 새 분석을 받으면
        꺼지는 태스크가 쥐게 되니 받기부터 멈추고, 드레인 중에도 사용자 중지가 닿도록 취소 감시는
        드레인을 마친 뒤 거둡니다. 분석 큐는 취소하지 않고 마감을 기다리고 나머지는 끕니다.

        모든 lane 이 한 루프를 나눠 쓰므로 루프 지연은 어느 배포에서나 잽니다. 분석 큐 받기도
        이것을 봅니다.
        """
        lag = _spawn(self._lag_monitor.run(), "loop-lag")
        live = _start_live_lane(self._settings.runtime, self._live_workers)
        queue = None if self._queue is None else _spawn(self._queue.run(), "queue")
        sweep = None if self._sweep is None else _spawn(self._sweep.run(), "deleted-note-sweep")
        consumers = [
            (consumer, _spawn_consumer(consumer, "analysis-queue")) for consumer in self._consumers
        ]
        try:
            async with self._turns.watching():
                try:
                    yield
                finally:
                    _stop_intake(consumers)
                    await self._turns.drain()
        finally:
            await _stop_workers(consumers, *live, queue, sweep, lag)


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
) -> Assembly:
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
