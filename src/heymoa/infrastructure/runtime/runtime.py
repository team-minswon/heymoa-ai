"""기동과 종료를 순서 있는 단계로 나눕니다."""

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from functools import partial

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.connections import check_all
from heymoa.infrastructure.observability.process.startup import StartupObserver
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.runtime.adapters import build_host_of
from heymoa.infrastructure.runtime.config import Settings
from heymoa.infrastructure.runtime.connections import open_connections
from heymoa.infrastructure.runtime.lanes import Lane, LaneParts
from heymoa.infrastructure.runtime.shared import Shared, build_shared, policy_languages
from heymoa.infrastructure.runtime.workers import WorkerSupervisor

__all__ = ["Runtime", "Stage", "container"]

logger = logging.getLogger(__name__)

type Stage = Callable[[], AbstractAsyncContextManager[None]]
"""기동 때 열고 종료 때 닫는 한 단계입니다. 목록 순서대로 열고 역순으로 닫습니다."""


class Runtime:
    """기동과 종료의 단계 묶음입니다. 단계를 다 연 뒤 `shared` 와 각 lane 이 만든 것을 읽습니다."""

    shared: Shared

    def __init__(
        self, settings: Settings, policies: Policies | None = None, *, lanes: Sequence[Lane]
    ) -> None:
        self._settings = settings
        self._policies = policies
        self._lanes = tuple(lanes)
        self._workers = WorkerSupervisor()
        self._startup: StartupObserver | None = None

    def _observer(self) -> StartupObserver:
        """기동 관측자를 처음 쓸 때 만듭니다. 만들다 실패하면 `_quietly` 가 삼킵니다."""
        if self._startup is None:
            self._startup = StartupObserver()
        return self._startup

    @property
    def stages(self) -> tuple[Stage, ...]:
        return self._timed(
            (
                ("policies", _opening(self._read_policies)),
                ("connections", self._connect),
                ("check", _opening(self._check)),
                ("shared", _opening(self._share)),
                *(
                    (f"lane.{lane.name}", _opening(partial(self._build_lane, lane)))
                    for lane in self._lanes
                ),
                ("workers", self._run_workers),
            )
        )

    def _timed(self, named: Sequence[tuple[str, Stage]]) -> tuple[Stage, ...]:
        """단계마다 연 시간을 남기게 감쌉니다. 첫 단계 앞에서 켠 lane 을, 마지막 단계 뒤에서 전체 시간을 남깁니다."""
        began: list[float] = []
        last = named[-1][0]

        def timed(name: str, stage: Stage) -> Stage:
            @asynccontextmanager
            async def opening() -> AsyncGenerator[None]:
                started = time.perf_counter()
                if not began:
                    began.append(started)
                    _quietly(lambda: self._observer().report_start(self._enabled_lanes()))
                async with stage():
                    elapsed_ms = (time.perf_counter() - started) * 1000
                    _quietly(lambda: self._observer().report_stage(name, elapsed_ms))
                    if name == last:
                        total_ms = (time.perf_counter() - began[0]) * 1000
                        _quietly(lambda: self._observer().report_ready(total_ms))
                    yield

            return opening

        return tuple(timed(name, stage) for name, stage in named)

    def _enabled_lanes(self) -> list[str]:
        return sorted(lane.name for lane in self._lanes if lane.is_enabled(self._settings))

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
        await check_all(self._opened.opened)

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
    """단계를 순서대로 열고 역순으로 닫습니다. 웹 앱 없이 서비스를 쓰는 스크립트가 씁니다."""
    runtime = Runtime(settings or Settings.from_env(), policies, lanes=lanes)
    async with AsyncExitStack() as stack:
        for stage in runtime.stages:
            await stack.enter_async_context(stage())
        yield runtime


def _quietly(report: Callable[[], None]) -> None:
    """관측을 남깁니다. 남기다 실패해도 기동은 이어 갑니다."""
    try:
        report()
    except Exception as broken:  # noqa: BLE001
        logger.debug("기동 관측을 남기지 못했습니다: error_type=%s", type(broken).__name__)


def _opening(step: Callable[[], Awaitable[None] | None]) -> Stage:
    """닫을 것이 없는 단계로 감쌉니다."""

    @asynccontextmanager
    async def stage() -> AsyncGenerator[None]:
        pending = step()
        if pending is not None:
            await pending
        yield

    return stage
