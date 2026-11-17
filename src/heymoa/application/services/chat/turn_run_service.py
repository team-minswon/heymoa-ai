"""턴 하나를 백그라운드 태스크로 돌려 사건을 스트림에 씁니다."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import cast

from heymoa.application.dto.turn_events import (
    TurnEvent,
)
from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION
from heymoa.application.interfaces.chat.turn_heartbeat import TurnHeartbeat
from heymoa.application.interfaces.chat.turn_observer import StopPath, TurnObserver
from heymoa.application.interfaces.chat.turn_stream import TurnStream
from heymoa.application.policies.runtime import WRITE_PROTECT_SECONDS
from heymoa.application.services.chat.turn_relay import (
    DELTA_INTERVAL_SECONDS,
    TERMINAL_RETRY_SECONDS,
    TurnRelay,
    Wire,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import (
    CapacityError,
    DrainingError,
)
from heymoa.domain.value_objects.language import Language

__all__ = ["CANCEL_SWEEP_SECONDS", "TurnRunService"]

logger = logging.getLogger(__name__)

CANCEL_SWEEP_SECONDS = 3.0
"""이 프로세스가 도는 턴들의 취소 키를 한 번에 보는 **간격**입니다(조회가 끝난 뒤부터 잽니다). 평소 중지는
알림이 바로 닿고, 이 주기는 구독이 끊긴 동안 사라진 알림을 줍습니다. 감지 상한이 아닙니다 — 조회가
느리거나 실패하면 그만큼 늦고, 그동안에는 프레임을 쓸 때마다 보는 키 확인이 더 쓰지 않게 막습니다."""

_RELISTEN_SECONDS = (0.5, 30.0)
"""구독이 끊겼을 때 다시 붙기 전에 쉬는 시간의 처음과 상한입니다. 실패가 이어지면 두 배씩 늘립니다."""


class TurnRunService:
    """턴 태스크의 입장 · 중지 감시 · 드레인을 맡습니다.

    Args:
        capacity: 이 태스크가 동시에 돌리는 턴의 상한입니다. `None` 이면 상한이 없습니다.
    """

    def __init__(
        self,
        stream: TurnStream,
        wire: Wire,
        *,
        turn_timeout_seconds: float,
        sweep_seconds: float = CANCEL_SWEEP_SECONDS,
        capacity: int | None = None,
        admission_wait: float = 0.0,
        retry_after: int = 10,
        delta_interval: float = DELTA_INTERVAL_SECONDS,
        terminal_retry: tuple[float, ...] = TERMINAL_RETRY_SECONDS,
        drain_seconds: float | None = None,
        drain_settle_seconds: float = 5.0,
        observer: TurnObserver | None = None,
        write_protect_seconds: float = WRITE_PROTECT_SECONDS,
        heartbeat: TurnHeartbeat | None = None,
        failure_messages: Mapping[Language, Mapping[str, str]] | None = None,
    ) -> None:
        """Args:
        turn_timeout_seconds: 실행 전체의 상한입니다.
        drain_seconds: 종료 때 도는 턴을 기다리는 상한입니다. `None` 이면 끝까지 기다립니다.
        drain_settle_seconds: 끊은 턴이 정리되기를 더 기다리는 시간입니다.
        write_protect_seconds: 승인된 쓰기가 취소 뒤에도 마치도록 더 기다리는 시간입니다.
        """
        self._relay = TurnRelay(
            stream,
            wire,
            turn_timeout_seconds=turn_timeout_seconds,
            delta_interval=delta_interval,
            terminal_retry=terminal_retry,
            heartbeat=heartbeat,
            failure_messages=failure_messages,
        )
        self._stream = stream
        self._heartbeat = heartbeat
        self._admitting = 0
        self._sweep_seconds = sweep_seconds
        self._tasks: set[asyncio.Task[None]] = set()
        self._running: dict[str, asyncio.Task[None]] = {}
        """턴 id → 그 턴을 돌리는 태스크입니다. 알림과 주기 확인이 끊을 턴을 여기서 찾습니다."""
        self._draining = False
        self._intake_stopped = asyncio.Event()
        self._capacity = capacity
        self._admission_wait = admission_wait
        self._retry_after = retry_after
        self._freed = asyncio.Event()
        self._drain_seconds = drain_seconds
        self._drain_settle_seconds = drain_settle_seconds
        self._write_protect_seconds = write_protect_seconds
        self._cut: set[asyncio.Task[None]] = set()
        self._stopping: dict[asyncio.Task[None], _Stop] = {}
        """사용자 중지로 끊은 태스크입니다. 같은 턴을 두 번 끊지 않고, 드레인이 다시 끊지 않게 합니다."""
        self._observer = observer or TurnObserver()
        self._observer.bind(lambda: len(self._tasks), capacity)

    @property
    def draining(self) -> bool:
        return self._draining

    @property
    def running(self) -> int:
        return len(self._tasks)

    @property
    def capacity(self) -> int | None:
        return self._capacity

    async def admit(
        self,
        events: AsyncGenerator[TurnEvent, None],
        *,
        turn_id: str,
        chat_id: str,
        language: Language = Language.KO,
    ) -> str | None:
        """자리를 잡은 뒤 태스크를 만듭니다.

        Raises:
            CapacityError: `admission_wait` 안에 자리를 잡지 못했을 때 올립니다.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._admission_wait
        while not self._draining and self._full():
            remaining = deadline - loop.time()
            if remaining <= 0:
                await events.aclose()
                raise CapacityError(self._retry_after)
            self._freed.clear()
            with suppress(TimeoutError):
                await asyncio.wait_for(self._freed.wait(), remaining)
        self._admitting += 1
        token = None
        try:
            if self._draining:
                raise DrainingError("종료 중이라 새 턴을 받지 않습니다")
            if self._heartbeat is not None:
                token = await self._heartbeat.open_execution(turn_id)
            self.start(
                events, turn_id=turn_id, chat_id=chat_id, heartbeat_token=token, language=language
            )
            return token
        except BaseException:
            await events.aclose()
            if token is not None and self._heartbeat is not None:
                await self._heartbeat.close_execution(turn_id, token)
            raise
        finally:
            self._admitting -= 1
            self._freed.set()

    def _full(self) -> bool:
        return self._capacity is not None and len(self._tasks) + self._admitting >= self._capacity

    def start(
        self,
        events: AsyncGenerator[TurnEvent, None],
        *,
        turn_id: str,
        chat_id: str,
        heartbeat_token: str | None = None,
        language: Language = Language.KO,
    ) -> None:
        """태스크를 만들어 레지스트리에 넣습니다. 끝나면 스스로 빠집니다."""
        if self._draining:
            raise DrainingError("종료 중이라 새 턴을 받지 않습니다")
        task = asyncio.create_task(
            self._execute(events, turn_id, chat_id, heartbeat_token, language),
            name=f"turn:{turn_id}",
        )
        self._tasks.add(task)
        task.add_done_callback(self._release)

    def _release(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        self._cut.discard(task)
        self._stopping.pop(task, None)
        self._freed.set()

    async def run(self) -> None:
        """취소 감시를 돌리다가, 받기가 멈추면 도는 턴을 마감하고 돌아옵니다."""
        async with self.watching():
            await self._intake_stopped.wait()
            await self.drain()

    def stop_intake(self) -> None:
        """새 턴을 더 받지 않습니다. 도는 턴은 `run()` 이 마감합니다."""
        self._draining = True
        self._intake_stopped.set()

    @asynccontextmanager
    async def watching(self) -> AsyncIterator[None]:
        """취소 알림 구독과 주기 확인을 띄우고, 드레인을 마친 뒤 거둡니다."""
        watchers = (
            asyncio.create_task(self._listen(), name="turn-cancel:listen"),
            asyncio.create_task(self._sweep(), name="turn-cancel:sweep"),
        )
        try:
            yield
        finally:
            for watcher in watchers:
                watcher.cancel()
            await asyncio.gather(*watchers, return_exceptions=True)

    async def drain(self) -> None:
        """도는 턴이 끝나기를 `drain_seconds` 까지 기다리고, 넘긴 턴은 취소합니다."""
        self._draining = True
        pending = set(self._tasks)
        logger.info("드레인을 시작합니다: 남은 턴=%d", len(pending))
        if pending:
            _, late = await asyncio.wait(pending, timeout=self._drain_seconds)
            if late:
                await self._cut_late(late)
        logger.info("드레인을 마쳤습니다")

    async def _cut_late(self, late: set[asyncio.Task[None]]) -> None:
        """늦은 턴을 취소합니다. 사용자 중지가 이미 취소한 턴은 다시 취소하지 않고 기다립니다."""
        logger.warning(
            "드레인 상한을 넘긴 턴을 멈춥니다: 턴=%s", sorted(task.get_name() for task in late)
        )
        cutting = {task for task in late if task not in self._stopping and not task.cancelling()}
        self._cut.update(cutting)
        for task in cutting:
            task.cancel()
        _, stuck = await asyncio.wait(
            late, timeout=self._write_protect_seconds + self._drain_settle_seconds
        )
        if stuck:
            logger.warning(
                "멈추지 않은 턴이 있어 그대로 둡니다: 턴=%s",
                sorted(task.get_name() for task in stuck),
            )

    async def _run(
        self,
        events: AsyncGenerator[TurnEvent, None],
        turn_id: str,
        chat_id: str,
        language: Language = Language.KO,
    ) -> None:
        """턴 하나를 돌립니다. 사용자 중지가 낸 취소 하나뿐일 때만 삼킵니다."""
        run = cast(asyncio.Task[None], asyncio.current_task())
        self._running[turn_id] = run
        try:
            reason = await self._relay.relay_within_limit(events, turn_id, chat_id, language)
        except asyncio.CancelledError:
            execution = CURRENT_TURN_EXECUTION.get()
            if execution is not None and (
                execution.lost or (execution.lease is not None and execution.lease.lost)
            ):
                self._observer.ended("lease_lost")
                raise
            stop = self._stopping.get(run)
            if stop is not None and run.cancelling() <= 1:
                logger.info("중지를 보고 턴을 끊었습니다: turn_id=%s path=%s", turn_id, stop.path)
                self._observer.ended("stopped_notify" if stop.path == "notify" else "stopped_sweep")
                self._observer.stopped(asyncio.get_running_loop().time() - stop.seen)
            else:
                if run in self._cut:
                    await self._relay.notify_restart(turn_id, language)
                    self._observer.ended("drain_cut")
                raise
        else:
            self._observer.ended(reason)
        finally:
            if self._running.get(turn_id) is run:
                del self._running[turn_id]

    async def _execute(
        self,
        events: AsyncGenerator[TurnEvent, None],
        turn_id: str,
        chat_id: str,
        heartbeat_token: str | None,
        language: Language = Language.KO,
    ) -> None:
        if heartbeat_token is None or self._heartbeat is None:
            await self._run(events, turn_id, chat_id, language)
            return
        async with self._heartbeat.hold_execution(turn_id, heartbeat_token):
            await self._run(events, turn_id, chat_id, language)

    def _stop(self, turn_id: str, path: StopPath, cancelled_at_ms: int | None) -> None:
        """중지를 본 턴을 끊습니다. 이 프로세스가 돌리지 않는 턴이거나 이미 끊고 있는 턴이면 버립니다."""
        run = self._running.get(turn_id)
        if run is None or run in self._stopping or run in self._cut or run.cancelling():
            return
        loop = asyncio.get_running_loop()
        self._stopping[run] = _Stop(path, loop.time())
        if cancelled_at_ms is not None:
            self._observer.detected(path, time.time() - cancelled_at_ms / 1000)
        run.cancel()

    async def _listen(self) -> None:
        """취소 알림을 받는 대로 턴을 끊습니다. 구독이 끊기면 쉬었다가 다시 구독합니다."""
        loop = asyncio.get_running_loop()
        first, ceiling = _RELISTEN_SECONDS
        pause = first
        while True:
            started = loop.time()
            try:
                async for notice in self._stream.cancel_notices():
                    self._stop(notice.turn_id, "notify", notice.cancelled_at_ms)
            except Exception as error:
                self._observer.watch_failed("notify")
                logger.warning(
                    "취소 알림 구독이 끊겨 다시 붙습니다: error_type=%s %s",
                    type(error).__name__,
                    failure_where(error),
                )
            pause = first if loop.time() - started > ceiling else pause
            await asyncio.sleep(pause)
            pause = min(pause * 2, ceiling)

    async def _sweep(self) -> None:
        """도는 턴들의 취소 키를 한 번에 확인합니다. 조회가 실패하면 다음 주기에 다시 봅니다."""
        while True:
            await asyncio.sleep(self._sweep_seconds)
            turn_ids = list(self._running)
            if not turn_ids:
                continue
            try:
                cancelled = await self._stream.cancelled_among(turn_ids)
            except Exception as error:
                self._observer.watch_failed("sweep")
                logger.debug(
                    "취소 키를 보지 못했습니다: turns=%d error_type=%s %s",
                    len(turn_ids),
                    type(error).__name__,
                    failure_where(error),
                )
                continue
            for turn_id, cancelled_at_ms in cancelled.items():
                self._stop(turn_id, "sweep", cancelled_at_ms)


@dataclass(frozen=True, slots=True)
class _Stop:
    path: StopPath
    seen: float
    """중지를 본 루프 시각입니다. 끝날 때 `stopped` 지연을 잽니다."""
