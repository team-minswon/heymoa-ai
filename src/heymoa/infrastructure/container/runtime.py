"""기동과 종료를 순서 있는 단계로 나눕니다."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from functools import partial

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.container.adapters import build_host_of
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.connections import open_connections, verify_standard
from heymoa.infrastructure.container.lanes import Lane, LaneParts
from heymoa.infrastructure.container.shared import Shared, build_shared, policy_languages
from heymoa.infrastructure.container.workers import WorkerSupervisor
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["Runtime", "Stage", "container"]

logger = logging.getLogger(__name__)

type Stage = Callable[[], AbstractAsyncContextManager[None]]
"""기동 때 열고 종료 때 닫는 한 단계입니다. 단계는 목록 순서대로 열리고 역순으로 닫힙니다."""


class Runtime:
    """기동과 종료의 단계입니다. lane 을 더해도 이 클래스는 고치지 않습니다.

    단계를 다 연 뒤 `shared` 와 각 lane 이 만든 것을 읽습니다. 로그 설정은 진입점이 겁니다.
    """

    shared: Shared

    def __init__(
        self, settings: Settings, policies: Policies | None = None, *, lanes: Sequence[Lane]
    ) -> None:
        self._settings = settings
        self._policies = policies
        self._lanes = tuple(lanes)
        self._workers = WorkerSupervisor()

    @property
    def stages(self) -> tuple[Stage, ...]:
        return (
            _opening(self._read_policies),
            self._connect,
            _opening(self._check),
            _opening(self._share),
            *(_opening(partial(self._build_lane, lane)) for lane in self._lanes),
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
        self.shared = build_shared(self._settings, self._bundles, self._opened)
        self._workers.add(self.shared.lag_monitor, "loop-lag")

    def _build_lane(self, lane: Lane) -> None:
        if lane.is_enabled(self._settings):
            parts = LaneParts(self._settings, self._policy, self._opened, self.shared)
            lane.build(parts, self._workers)

    @asynccontextmanager
    async def _run_workers(self) -> AsyncGenerator[None]:
        async with self._workers.running():
            yield


@asynccontextmanager
async def container(
    settings: Settings | None = None, policies: Policies | None = None, *, lanes: Sequence[Lane]
) -> AsyncGenerator[Runtime]:
    """단계를 순서대로 열고 역순으로 닫습니다. 웹 앱 없이 서비스를 쓰는 스크립트의 자리입니다."""
    runtime = Runtime(settings or Settings.from_env(), policies, lanes=lanes)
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
