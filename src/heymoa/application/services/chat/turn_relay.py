"""턴 하나의 사건을 스트림에 옮겨 씁니다. 상한을 걸고, 못 끝낸 턴에는 종료 프레임을 남깁니다.

`TurnRunService` 가 태스크 수명(입장 · 중지 · 드레인)을 갖고, 이 클래스는 그 태스크 안에서 도는 쓰기만 갖습니다.
"""

import asyncio
import logging
import math
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import aclosing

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
from heymoa.application.interfaces.turn_observer import TurnEnd
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.application.policies.failures import code_of
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError, ServiceRestartingError
from heymoa.domain.value_objects.language import Language

__all__ = [
    "DELTA_INTERVAL_SECONDS",
    "TERMINAL_DEADLINE_SECONDS",
    "TERMINAL_RETRY_SECONDS",
    "TURN_TIMED_OUT",
    "TurnRelay",
    "Wire",
]

logger = logging.getLogger(__name__)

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


class TurnRelay:
    def __init__(
        self,
        stream: TurnStream,
        wire: Wire,
        *,
        turn_timeout_seconds: float,
        delta_interval: float = DELTA_INTERVAL_SECONDS,
        terminal_retry: tuple[float, ...] = TERMINAL_RETRY_SECONDS,
        heartbeat: TurnHeartbeat | None = None,
        english_failures: Mapping[str, str] | None = None,
    ) -> None:
        self._stream = stream
        self._wire = wire
        self._turn_timeout = turn_timeout_seconds
        self._delta_interval = delta_interval
        self._terminal_retry = terminal_retry
        self._heartbeat = heartbeat
        self._english_failures = english_failures or {}

    async def relay_within_limit(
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

    async def notify_restart(self, turn_id: str, language: Language = Language.KO) -> None:
        """드레인이 끊은 턴이 server 에 이유를 남깁니다. 소스는 이미 닫혀 락이 풀렸습니다.

        사용자가 이미 중지한 턴이면 스트림이 안 씁니다. 쓰기는 `TERMINAL_DEADLINE_SECONDS` 까지만 기다리고
        넘기면 거둡니다. 남기면 자원이 닫힌 뒤에 닿습니다.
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
            if not write.done():
                write.cancel()
                await asyncio.wait({write})

    async def _relay(
        self,
        events: AsyncGenerator[TurnEvent, None],
        turn_id: str,
        language: Language = Language.KO,
    ) -> TurnEnd:
        """사건 밖에서 터진 실패(락 · DB)에도 종료 프레임을 남깁니다. server 가 5분 침묵을 기다리지 않게 합니다."""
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

        못 썼으면 로그를 남기고 `_WriteFailedError` 를 올립니다. 부른 쪽이 종료 프레임을 다시 씁니다.
        종료 · 승인 대기 프레임을 쓰면 실행 생존 키를 닫아 server 의 재개가 자리를 잡게 합니다."""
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
            execution = CURRENT_TURN_EXECUTION.get()
            if execution is not None and self._heartbeat is not None:
                await self._heartbeat.close_execution(turn_id, execution.token)
        return written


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
