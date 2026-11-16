"""기동과 종료를 순서 있는 단계로 나눕니다."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from functools import partial
from typing import Any

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequestDto
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.services.chat.turn_run_service import TurnRunService, Wire
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.container.adapters import build_host_of
from heymoa.infrastructure.container.analysis_lanes import meeting_queue_consumer
from heymoa.infrastructure.container.assembly import (
    Assembly,
    assemble,
    build_shared,
    policy_languages,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.connections import open_connections, verify_standard
from heymoa.infrastructure.container.lanes import deleted_note_sweep, queue_consumer
from heymoa.infrastructure.container.live_lanes import (
    LiveNudges,
    live_dispatch,
    live_index,
    live_link,
)
from heymoa.infrastructure.container.workers import (
    Worker,
    serving_turns,
    spawn,
    spawn_consumer,
    start_live_lane,
    stop_intake,
    stop_workers,
)
from heymoa.infrastructure.llm.chat_title import GatewayChatTitles
from heymoa.infrastructure.observability.chat_turns import ChatTurnObserver
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

__all__ = ["MeetingRequestParser", "Runtime", "Stage", "container"]

logger = logging.getLogger(__name__)

type MeetingRequestParser = Callable[[Mapping[str, Any], TrustedOrigins], MeetingAnalysisRequestDto]

type Stage = Callable[[], AbstractAsyncContextManager[None]]
"""기동 때 열고 종료 때 닫는 한 단계입니다. 단계는 목록 순서대로 열리고 역순으로 닫힙니다."""


class Runtime:
    """기동과 종료의 단계, 그리고 단계가 만든 것입니다.

    단계를 다 연 뒤 `assembly` 와 `turns` 를 읽습니다. 로그 설정은 진입점이 겁니다.
    """

    assembly: Assembly
    turns: TurnRunService

    def __init__(
        self,
        settings: Settings,
        policies: Policies | None = None,
        *,
        turn_entry: Wire,
        meeting_request: MeetingRequestParser | None = None,
    ) -> None:
        """`turn_entry` 와 `meeting_request` 는 웹 표면의 변환기와 스키마라 진입점이 넘깁니다."""
        self._settings = settings
        self._policies = policies
        self._turn_entry = turn_entry
        self._meeting_request = meeting_request
        self._live: Callable[[], Sequence[tuple[Worker, str]]] = list
        self._queue: Worker | None = None
        self._sweep: Worker | None = None
        self._consumers: list[AnalysisQueueConsumer] = []

    @property
    def stages(self) -> tuple[Stage, ...]:
        return (
            _opening(self._read_policies),
            self._connect,
            _opening(self._check),
            _opening(self._share),
            _opening(self._assemble),
            _opening(self._build_chat),
            _opening(self._build_meeting_analysis),
            _opening(self._build_live),
            _opening(self._build_deletion),
            self._run_workers,
        )

    def _read_policies(self) -> None:
        self._bundles = policy_languages(
            self._policies, self._settings.runtime.policy_manifest_path
        )
        self._policy = self._bundles[Language.KO]

    @asynccontextmanager
    async def _connect(self) -> AsyncGenerator[None]:
        async with open_connections(self._settings, self._policy) as opened:
            self._opened = opened
            yield

    async def _check(self) -> None:
        logger.info("조립을 마쳤습니다: db=%s", build_host_of(self._settings.database.url))
        await verify_standard(self._settings, self._policy, self._opened.embeddings)

    def _share(self) -> None:
        self._shared = build_shared(self._settings, self._bundles, self._opened)

    def _assemble(self) -> None:
        settings, policy, opened, shared = self._settings, self._policy, self._opened, self._shared
        self.assembly = assemble(
            settings,
            policy,
            opened.registry,
            opened.server,
            shared.checkpointer,
            shared.prompts,
            shared.tokenizer,
            opened.stream,
            shared.models,
            embeddings=opened.embeddings,
            languages=shared.languages,
            webs=shared.webs,
            web=shared.webs[Language.KO],
            titles=GatewayChatTitles(
                opened.web_http,
                policy.chat.title,
                base_url=settings.llm.base_url,
                api_key=settings.llm.api_key.get_secret_value(),
                prompts=shared.prompts,
                providers=policy.gateway.allowed_providers,
            ),
        )

    def _build_chat(self) -> None:
        assembly = self.assembly
        admission, drain = assembly.chat_admission, assembly.chat_drain
        self.turns = TurnRunService(
            assembly.turn_stream,
            self._turn_entry,
            turn_timeout_seconds=assembly.turn_timeout_seconds,
            sweep_seconds=self._settings.stream.cancel_sweep_seconds,
            capacity=admission.max_running_turns,
            admission_wait=admission.wait_seconds,
            retry_after=admission.retry_after_seconds,
            drain_seconds=drain.seconds,
            drain_settle_seconds=drain.settle_seconds,
            observer=ChatTurnObserver(),
            heartbeat=assembly.turn_heartbeat,
            english_failures=assembly.english_failures,
        )

    def _build_meeting_analysis(self) -> None:
        if not self._settings.runtime.analysis_consumer_enabled:
            return
        if self._meeting_request is None:
            raise ValueError("분석 큐를 켜려면 요청 스키마가 필요합니다")
        parse, origins = self._meeting_request, self.assembly.callback_origins
        self._consumers.append(
            meeting_queue_consumer(
                self._settings,
                self._policy,
                self._opened.server,
                self.assembly.meeting_analysis,
                lambda body: parse(body, origins),
                origins.target_for,
                self._shared.lag_monitor,
                self._shared.models,
                self._shared.prompts,
            )
        )

    def _build_live(self) -> None:
        self._live = self._live_workers

    def _live_workers(self) -> list[tuple[Worker, str]]:
        settings, policy, opened, shared = self._settings, self._policy, self._opened, self._shared
        nudges = LiveNudges()
        dispatch = live_dispatch(
            settings,
            policy,
            opened.server,
            self.assembly.context_classifier,
            shared.tokenizer,
            registry=opened.registry,
            judge_client=opened.judge_http,
            nudges=nudges,
        )
        indexer = live_index(policy, opened.server, registry=opened.registry, nudges=nudges)
        link = live_link(
            settings,
            policy,
            opened.server,
            shared.models,
            shared.prompts,
            shared.checkpointer,
            registry=opened.registry,
            nudges=nudges,
            languages=shared.languages,
        )
        return [(dispatch, "live-dispatch"), (indexer, "live-index"), (link, "live-link")]

    def _build_deletion(self) -> None:
        if self._settings.runtime.queue_consumer_enabled:
            registry, server = self._opened.registry, self._opened.server
            self._queue = queue_consumer(self._settings, self._policy, registry, server)
            self._sweep = deleted_note_sweep(registry)

    @asynccontextmanager
    async def _run_workers(self) -> AsyncGenerator[None]:
        """워커를 띄우고, 닫을 때 턴을 마감한 뒤 워커를 정리합니다. 띄우다 실패해도 띄운 것까지만 정리합니다."""
        lag: asyncio.Task[None] | None = None
        live: tuple[asyncio.Task[None], ...] = ()
        queue: asyncio.Task[None] | None = None
        sweep: asyncio.Task[None] | None = None
        consumers: list[tuple[AnalysisQueueConsumer, asyncio.Task[None]]] = []
        try:
            lag = spawn(self._shared.lag_monitor.run(), "loop-lag")
            live = start_live_lane(self._settings.runtime, self._live)
            queue = None if self._queue is None else spawn(self._queue.run(), "queue")
            sweep = None if self._sweep is None else spawn(self._sweep.run(), "deleted-note-sweep")
            consumers = [
                (consumer, spawn_consumer(consumer, "analysis-queue"))
                for consumer in self._consumers
            ]
            async with serving_turns(self.turns, partial(stop_intake, consumers)):
                yield
        finally:
            await stop_workers(consumers, *live, queue, sweep, lag)


@asynccontextmanager
async def container(
    settings: Settings | None = None,
    policies: Policies | None = None,
    *,
    turn_entry: Wire,
    meeting_request: MeetingRequestParser | None = None,
) -> AsyncGenerator[Runtime]:
    """단계를 순서대로 열고 역순으로 닫습니다. 웹 앱 없이 서비스를 쓰는 스크립트의 자리입니다."""
    runtime = Runtime(
        settings or Settings.from_env(),
        policies,
        turn_entry=turn_entry,
        meeting_request=meeting_request,
    )
    async with AsyncExitStack() as stack:
        for stage in runtime.stages:
            await stack.enter_async_context(stage())
        yield runtime


def _opening(step: Callable[[], Awaitable[None] | None]) -> Stage:
    """닫을 것이 없는 단계입니다."""

    @asynccontextmanager
    async def stage() -> AsyncGenerator[None]:
        pending = step()
        if pending is not None:
            await pending
        yield

    return stage
