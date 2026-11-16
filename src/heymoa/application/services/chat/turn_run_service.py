"""턴 하나를 백그라운드 태스크로 돌려 사건을 스트림에 씁니다.

요청은 `202` 로 끊기고, 이 태스크가 그래프를 끝까지 돌립니다. server 는 스트림만 봅니다.
"""

import asyncio
import logging
import math
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass
from typing import cast

from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ThinkingDelta,
    TurnEvent,
    TurnFailed,
    TurnFinished,
)
from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION
from heymoa.application.interfaces.turn_heartbeat import TurnHeartbeat
from heymoa.application.interfaces.turn_observer import StopPath, TurnEnd, TurnObserver
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.application.policies.failures import code_of
from heymoa.application.policies.runtime import WRITE_PROTECT_SECONDS
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import (
    CapacityError,
    DomainError,
    DrainingError,
    ServiceRestartingError,
)
from heymoa.domain.value_objects.language import Language

__all__ = [
    "CANCEL_SWEEP_SECONDS",
    "DELTA_INTERVAL_SECONDS",
    "TERMINAL_RETRY_SECONDS",
    "TURN_TIMED_OUT",
    "TurnRunService",
    "Wire",
]

logger = logging.getLogger(__name__)

CANCEL_SWEEP_SECONDS = 3.0
"""이 프로세스가 도는 턴들의 취소 키를 한 번에 보는 **간격**입니다(조회가 끝난 뒤부터 잽니다). 평소 중지는
알림이 바로 닿고, 이 주기는 구독이 끊긴 동안 사라진 알림을 줍습니다. 감지 상한이 아닙니다 — 조회가
느리거나 실패하면 그만큼 늦고, 그동안에는 프레임을 쓸 때마다 보는 키 확인이 더 쓰지 않게 막습니다."""

_RELISTEN_SECONDS = (0.5, 30.0)
"""구독이 끊겼을 때 다시 붙기 전에 쉬는 시간의 처음과 상한입니다. 실패가 이어지면 두 배씩 늘립니다."""

DELTA_INTERVAL_SECONDS = 0.1
"""글자 조각을 모아 쓰는 창입니다. 모델이 빠를수록 조각이 잘아서, 조각마다 쓰면 쓰기가 모델 속도를
따라 늘어납니다. 첫 조각은 기다리지 않습니다."""

TERMINAL_RETRY_SECONDS = (0.5, 1.0, 2.0)
"""종료 프레임을 못 썼을 때 다시 쓰기 전에 쉬는 간격입니다. 몰림에서 연결 대기가 넘친 것처럼
잠깐 막힌 자리면 몇 초 안에 풀리고, 못 쓰면 server 워치독이 5분 뒤에야 굳힙니다."""

TERMINAL_DEADLINE_SECONDS = 5.0
"""드레인이 끊은 턴이 종료 프레임을 쓰는 데 쓰는 상한입니다. 재시도 간격의 합(3.5초)에 쓰기 호출 시간을 더한 값입니다."""

TURN_TIMED_OUT = "답이 너무 오래 걸려 이 턴을 멈췄습니다. 다시 보내 주세요."

_WRITE_FAILED = "답을 스트림에 쓰지 못해 턴을 멈췄습니다"

type Wire = Callable[[TurnEvent], tuple[str, str]]
"""사건을 스트림 엔트리(`event`, `data`)로. wire 스키마는 presentation 이 갖고 있어서
함수로 받습니다 — 여기서 import 하면 의존이 바깥으로 향합니다."""


class TurnRunService:
    """`capacity` 는 이 태스크가 동시에 돌리는 턴의 상한입니다. `None` 이면 상한이 없습니다.

    **넘치는 턴은 `202` 전에 거절합니다.** 받아 놓고 CPU 가 밀려 모든 턴의 첫 글자가 늦어지는
    것보다 다른 태스크로 가는 것이 낫습니다. 자리가 곧 빌 수 있어서 `admission_wait` 만큼은
    기다립니다 — 턴이 여럿 돌면 하나가 끝나는 간격이 짧습니다.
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
        english_failures: Mapping[str, str] | None = None,
    ) -> None:
        """`turn_timeout_seconds` 는 실행 전체의 상한입니다. 임대 갱신이나 heartbeat가 상한을 늘리지 않습니다.

        `drain_seconds` 는 종료 때 도는 턴을 기다리는 상한입니다(`None` 이면 끝까지). 넘긴 턴은 종료
        프레임을 쓰고 끊고, 끊긴 턴이 정리될 때까지 `drain_settle_seconds` 만 더 기다립니다.
        승인된 쓰기가 도는 턴은 취소 뒤에도 `write_protect_seconds` 까지 쓰기를 마치므로 그만큼 더 기다립니다."""
        self._english_failures = english_failures or {}
        self._stream = stream
        self._heartbeat = heartbeat
        self._admitting = 0
        self._wire = wire
        self._turn_timeout = turn_timeout_seconds
        self._sweep_seconds = sweep_seconds
        self._tasks: set[asyncio.Task[None]] = set()
        self._running: dict[str, asyncio.Task[None]] = {}
        """턴 id → 그 턴을 돌리는 태스크입니다. 알림과 주기 확인이 끊을 턴을 여기서 찾습니다."""
        self._draining = False
        self._intake_stopped = asyncio.Event()
        self._capacity = capacity
        self._admission_wait = admission_wait
        self._retry_after = retry_after
        self._delta_interval = delta_interval
        self._terminal_retry = terminal_retry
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
        logger.warning(
            "드레인 상한을 넘긴 턴을 멈춥니다: 턴=%s", sorted(task.get_name() for task in late)
        )
        # 정리 중인 태스크에 취소가 한 번 더 닿으면 락 해제의 await 가 끊깁니다(anyio 의 shield 는
        # 태스크 취소를 못 막습니다). 사용자 중지가 이미 취소한 턴은 다시 취소하지 않고 기다립니다.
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
        run = cast(asyncio.Task[None], asyncio.current_task())
        self._running[turn_id] = run
        try:
            reason = await self._relay_within_limit(events, turn_id, chat_id, language)
        except asyncio.CancelledError:
            # 사용자 중지가 낸 취소만 삼킵니다. 종료가 낸 취소는 그대로 올립니다.
            execution = CURRENT_TURN_EXECUTION.get()
            if execution is not None and (
                execution.lost or (execution.lease is not None and execution.lease.lost)
            ):
                self._observer.ended("lease_lost")
                raise
            stop = self._stopping.get(run)
            # 중지가 낸 취소 하나뿐일 때만 삼킵니다. 정리 중에 종료가 또 취소했으면 그 취소는 올립니다.
            if stop is not None and run.cancelling() <= 1:
                logger.info("중지를 보고 턴을 끊었습니다: turn_id=%s path=%s", turn_id, stop.path)
                self._observer.ended("stopped_notify" if stop.path == "notify" else "stopped_sweep")
                self._observer.stopped(asyncio.get_running_loop().time() - stop.seen)
            else:
                if run in self._cut:
                    await self._notify_restart(turn_id, language)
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

    async def _relay_within_limit(
        self,
        events: AsyncGenerator[TurnEvent, None],
        turn_id: str,
        chat_id: str,
        language: Language = Language.KO,
    ) -> TurnEnd:
        """턴 전체에 상한을 겁니다. 승인으로 멈춘 턴은 스트림이 거기서 끝나 사람을 기다리는 시간이 안 듭니다."""
        started = time.monotonic()
        try:
            async with asyncio.timeout(self._turn_timeout):
                return await self._relay(events, turn_id, language)
        except TimeoutError as error:
            logger.warning(
                "턴이 상한을 넘겨 끊었습니다: chat_id=%s turn_id=%s elapsed_ms=%d %s",
                chat_id,
                turn_id,
                (time.monotonic() - started) * 1000,
                failure_where(error),
            )
            await self._fail(turn_id, DomainError(TURN_TIMED_OUT), language)
            return "timeout"

    async def _notify_restart(self, turn_id: str, language: Language = Language.KO) -> None:
        """드레인이 끊은 턴이 server 에 이유를 남깁니다. 소스는 이미 닫혀 락이 풀렸습니다.

        사용자가 이미 중지한 턴이면 스트림이 안 씁니다. 쓰기는 `TERMINAL_DEADLINE_SECONDS` 까지만 기다리고 거둡니다.
        """
        logger.warning("드레인 상한을 넘겨 턴을 끊었습니다: turn_id=%s", turn_id)
        write = asyncio.create_task(
            self._fail(
                turn_id, ServiceRestartingError("서버가 업데이트되어 턴을 멈췄습니다"), language
            )
        )
        try:
            await asyncio.wait({write}, timeout=TERMINAL_DEADLINE_SECONDS)
        finally:
            # 한도를 넘긴 쓰기는 거두어 둡니다. 남기면 자원이 닫힌 뒤에 닿습니다.
            if not write.done():
                write.cancel()
                await asyncio.wait({write})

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
        """취소 알림을 받는 대로 끊습니다. 끊기면 쉬었다 다시 구독합니다 — 그사이 알림은 주기 확인이 줍습니다."""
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
            # 한동안 붙어 있었으면 처음 간격부터 다시 셉니다.
            pause = first if loop.time() - started > ceiling else pause
            await asyncio.sleep(pause)
            pause = min(pause * 2, ceiling)

    async def _sweep(self) -> None:
        """도는 턴들의 취소 키를 한 번에 봅니다. 알림이 사라져도 다음 조회에서 중지가 닿습니다."""
        while True:
            await asyncio.sleep(self._sweep_seconds)
            turn_ids = list(self._running)
            if not turn_ids:
                continue
            try:
                cancelled = await self._stream.cancelled_among(turn_ids)
            except Exception as error:
                self._observer.watch_failed("sweep")
                # 다음 주기에 다시 봅니다. 프레임을 쓸 때마다 키를 보니 중지가 영영 묻히지는 않습니다.
                logger.debug(
                    "취소 키를 보지 못했습니다: turns=%d error_type=%s %s",
                    len(turn_ids),
                    type(error).__name__,
                    failure_where(error),
                )
                continue
            for turn_id, cancelled_at_ms in cancelled.items():
                self._stop(turn_id, "sweep", cancelled_at_ms)

    async def _relay(
        self,
        events: AsyncGenerator[TurnEvent, None],
        turn_id: str,
        language: Language = Language.KO,
    ) -> TurnEnd:
        loop = asyncio.get_running_loop()
        deltas = _Deltas(self._delta_interval)
        try:
            async with aclosing(events) as source:
                async for event in source:
                    for ready in deltas.push(event, loop.time()):
                        if not await self._append(turn_id, ready):
                            return "stopped_write"
            for ready in deltas.drain():
                if not await self._append(turn_id, ready):
                    return "stopped_write"
            return "completed"
        except _WriteFailedError:
            await self._fail(turn_id, DomainError(_WRITE_FAILED), language)
        except Exception as exc:
            # 사건 하나 못 내고 터진 자리입니다(락·DB). 스트림은 살아 있으니 종료 프레임을
            # 남겨서 server 가 5분 침묵을 기다리지 않게 합니다.
            logger.error(
                "턴이 사건 밖에서 실패했습니다: turn_id=%s error_type=%s %s",
                turn_id,
                type(exc).__name__,
                failure_where(exc),
            )
            await self._fail(
                turn_id, exc if isinstance(exc, DomainError) else DomainError(str(exc)), language
            )
        return "failed"

    async def _fail(
        self, turn_id: str, cause: DomainError, language: Language = Language.KO
    ) -> None:
        """종료 프레임을 씁니다. 못 쓰면 `terminal_retry` 만큼 쉬며 다시 쓰고, 끝내 못 쓰면 접습니다."""
        message = self._english_failures.get(code_of(cause)) if language is Language.EN else None
        name, data = self._wire(TurnFailed(cause, message))
        for pause in (*self._terminal_retry, None):
            try:
                await self._stream.append(turn_id, name, data)
                return
            except Exception as error:
                if pause is None:
                    logger.error(
                        "종료 프레임을 끝내 못 써 워치독에 넘깁니다: turn_id=%s error_type=%s %s",
                        turn_id,
                        type(error).__name__,
                        failure_where(error),
                    )
                    return
                await asyncio.sleep(pause)

    async def _append(self, turn_id: str, event: TurnEvent) -> bool:
        """썼으면 참입니다. 중지된 턴이면 안 쓰고 거짓입니다 — server 가 이미 `turn_cancelled` 를 썼습니다.

        못 썼으면 로그를 남기고 `_WriteFailedError` 를 올립니다. 부른 쪽이 종료 프레임을 다시 씁니다."""
        name, data = self._wire(event)
        try:
            written = await self._stream.append(turn_id, name, data)
        except Exception as error:
            logger.error(
                "프레임을 스트림에 쓰지 못했습니다: turn_id=%s event=%s error_type=%s %s",
                turn_id,
                name,
                type(error).__name__,
                failure_where(error),
            )
            raise _WriteFailedError from error
        if not written:
            logger.info("중지를 봤습니다: turn_id=%s", turn_id)
        elif isinstance(event, ApprovalRequested | TurnFinished | TurnFailed):
            # 서버가 종료·대기를 읽은 뒤 재개할 때 이전 실행 생존 키가 자리를 막지 않습니다.
            execution = CURRENT_TURN_EXECUTION.get()
            if execution is not None and self._heartbeat is not None:
                await self._heartbeat.close_execution(turn_id, execution.token)
        return written


@dataclass(frozen=True, slots=True)
class _Stop:
    path: StopPath
    seen: float
    """중지를 본 루프 시각입니다. 끝날 때 `stopped` 지연을 잽니다."""


class _WriteFailedError(Exception):
    """사건 프레임을 못 썼습니다. 소스를 닫고 종료 프레임으로 넘어갑니다."""


type _Delta = TextDelta | ThinkingDelta


class _Deltas:
    """글자 조각을 모읍니다. 갈래(답·생각)의 첫 조각은 바로 내고, 그 뒤로는 창마다 한 번 냅니다.

    창은 조각이 올 때만 봅니다. 모델이 문장 가운데서 멈추면 창 하나 분량이 다음 사건까지
    머뭅니다 — 타이머를 두면 소스를 따로 읽는 태스크가 턴마다 하나 더 듭니다.
    """

    def __init__(self, interval: float) -> None:
        self._interval = interval
        self._kind: type[_Delta] | None = None
        self._pending: _Delta | None = None
        self._written_at = -math.inf

    def push(self, event: TurnEvent, now: float) -> list[TurnEvent]:
        if not isinstance(event, TextDelta | ThinkingDelta):
            self._kind = None
            return [*self.drain(), event]
        ready = []
        if type(event) is not self._kind:
            ready = self.drain()
            self._kind = type(event)
            self._written_at = -math.inf
        self._pending = event if self._pending is None else _joined(self._pending, event)
        if now - self._written_at >= self._interval:
            ready.extend(self.drain())
            self._written_at = now
        return ready

    def drain(self) -> list[TurnEvent]:
        pending, self._pending = self._pending, None
        return [] if pending is None else [pending]


def _joined(head: _Delta, tail: _Delta) -> _Delta:
    if isinstance(head, TextDelta) and isinstance(tail, TextDelta):
        return TextDelta(head.delta + tail.delta)
    if isinstance(head, ThinkingDelta) and isinstance(tail, ThinkingDelta):
        return ThinkingDelta(head.text + tail.text)
    raise TypeError("갈래가 다른 조각은 잇지 않습니다")
