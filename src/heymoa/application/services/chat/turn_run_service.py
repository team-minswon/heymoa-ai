"""턴 하나를 백그라운드 태스크로 돌려 사건을 스트림에 씁니다.

요청은 `202` 로 끊기고, 이 태스크가 그래프를 끝까지 돌립니다. server 는 스트림만 봅니다.
"""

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
from heymoa.application.interfaces.turn_heartbeat import TurnHeartbeat
from heymoa.application.interfaces.turn_observer import StopPath, TurnObserver
from heymoa.application.interfaces.turn_stream import TurnStream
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
    """`capacity` 는 이 태스크가 동시에 돌리는 턴의 상한입니다. `None` 이면 상한이 없습니다.

    **넘치는 턴은 `202` 전에 거절합니다.** 받아 놓고 CPU 가 밀려 모든 턴의 첫 글자가 늦어지는
    것보다 다른 태스크로 가는 것이 낫습니다. 자리가 곧 빌 수 있어서 `admission_wait` 만큼은
    기다립니다 — 턴이 여럿 돌면 하나가 끝나는 간격이 짧습니다.

    쪼개는 선(250줄)을 넘지만 나누지 않습니다. 남은 입장 · 중지 감시 · 드레인이 태스크 수명 상태
    (`_running` · `_stopping` · `_cut`)를 함께 읽고 써서, 나누면 상태를 주고받는 코드만 늘어납니다.
    중계 · 상한 · 종료 프레임 쓰기는 `TurnRelay` 가 갖습니다.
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
        """`turn_timeout_seconds` 는 실행 전체의 상한입니다. 임대 갱신이나 heartbeat가 상한을 늘리지 않습니다.

        `drain_seconds` 는 종료 때 도는 턴을 기다리는 상한입니다(`None` 이면 끝까지). 넘긴 턴은 종료
        프레임을 쓰고 끊고, 끊긴 턴이 정리될 때까지 `drain_settle_seconds` 만 더 기다립니다.
        승인된 쓰기가 도는 턴은 취소 뒤에도 `write_protect_seconds` 까지 쓰기를 마치므로 그만큼 더 기다립니다."""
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
        """자리를 잡은 뒤에 태스크를 만듭니다. `admission_wait` 안에 못 잡으면 `CapacityError` 입니다.

        판정과 등록 사이에 `await` 가 없어서 같은 루프의 두 요청이 자리 하나를 같이 잡지 못합니다.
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
        """태스크를 만들어 레지스트리에 넣습니다. 끝나면 스스로 빠집니다 — 성공·실패·취소 전부."""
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
        """취소 감시를 돌리다가, 받기가 멈추면 도는 턴을 마감하고 돌아옵니다.

        드레인 중에도 사용자 중지가 닿도록 감시는 드레인을 마친 뒤 거둡니다.
        """
        async with self.watching():
            await self._intake_stopped.wait()
            await self.drain()

    def stop_intake(self) -> None:
        """새 턴을 더 받지 않습니다. 도는 턴은 `run()` 이 마감합니다."""
        self._draining = True
        self._intake_stopped.set()

    @asynccontextmanager
    async def watching(self) -> AsyncIterator[None]:
        """취소 알림 구독과 주기 확인을 이 프로세스에 하나씩 띄웁니다. 드레인을 마친 뒤 거둡니다.

        드레인 중에도 중지는 닿아야 하므로 드레인을 이 안에서 부릅니다."""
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
        """도는 턴이 끝나기를 `drain_seconds` 까지 기다립니다. 새로 안 받습니다.

        넘긴 턴은 취소합니다. `_run` 이 종료 프레임을 쓰고, 소스가 닫히며 락이 풀립니다.
        취소를 삼키는 턴이 있어도 `drain_settle_seconds` 뒤에는 돌아옵니다.
        """
        self._draining = True
        pending = set(self._tasks)
        logger.info("드레인을 시작합니다: 남은 턴=%d", len(pending))
        if pending:
            _, late = await asyncio.wait(pending, timeout=self._drain_seconds)
            if late:
                await self._cut_late(late)
        logger.info("드레인을 마쳤습니다")

    async def _cut_late(self, late: set[asyncio.Task[None]]) -> None:
        """사용자 중지가 이미 취소한 턴은 다시 취소하지 않고 기다립니다.

        정리 중인 태스크에 취소가 한 번 더 닿으면 락 해제의 await 가 끊깁니다.
        """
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
        """사용자 중지가 낸 취소 하나뿐일 때만 삼킵니다. 종료가 낸 취소나 정리 중 겹친 취소는 올립니다."""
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
        """중지를 본 턴을 끊습니다. 알림과 주기 확인이 같이 씁니다. 이 프로세스가 안 돌리는 턴이면 버립니다.

        이미 끊고 있는 턴은 건드리지 않습니다 — 정리 중인 태스크에 취소가 한 번 더 닿으면 소스 정리(락 해제)가 끊깁니다."""
        run = self._running.get(turn_id)
        if run is None or run in self._stopping or run in self._cut or run.cancelling():
            return
        loop = asyncio.get_running_loop()
        self._stopping[run] = _Stop(path, loop.time())
        if cancelled_at_ms is not None:
            self._observer.detected(path, time.time() - cancelled_at_ms / 1000)
        run.cancel()

    async def _listen(self) -> None:
        """취소 알림을 받는 대로 끊습니다. 끊기면 쉬었다 다시 구독합니다 — 그사이 알림은 주기 확인이 줍습니다.

        한동안 붙어 있었으면 쉬는 간격을 처음부터 다시 셉니다.
        """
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
        """도는 턴들의 취소 키를 한 번에 봅니다. 알림이 사라져도 다음 조회에서 중지가 닿습니다.

        조회가 실패하면 다음 주기에 다시 봅니다. 프레임을 쓸 때마다 키를 보니 중지가 영영 묻히지는 않습니다.
        """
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
