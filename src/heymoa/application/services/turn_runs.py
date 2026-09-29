"""턴 하나를 백그라운드 태스크로 돌려 사건을 스트림에 씁니다.

요청은 `202` 로 끊기고, 이 태스크가 그래프를 끝까지 돌립니다. server 는 스트림만 봅니다.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing, suppress
from typing import cast

from heymoa.application.dto.turn_events import TurnEvent, TurnFailed
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError, DrainingError

__all__ = ["CANCEL_WATCH_SECONDS", "TURN_TIMED_OUT", "TurnRuns", "Wire"]

logger = logging.getLogger(__name__)

CANCEL_WATCH_SECONDS = 1.0
"""도는 턴마다 취소 키를 보는 간격입니다. 사건이 안 오는 동안(LLM 대기)에도 중지가 닿습니다."""

TURN_TIMED_OUT = "답이 너무 오래 걸려 이 턴을 멈췄습니다. 다시 보내 주세요."

type Wire = Callable[[TurnEvent], tuple[str, str]]
"""사건을 스트림 엔트리(`event`, `data`)로. wire 스키마는 presentation 이 갖고 있어서
함수로 받습니다 — 여기서 import 하면 의존이 바깥으로 향합니다."""


class TurnRuns:
    def __init__(
        self,
        stream: TurnStream,
        wire: Wire,
        *,
        turn_timeout_seconds: float,
        watch_seconds: float = CANCEL_WATCH_SECONDS,
    ) -> None:
        """`turn_timeout_seconds` 는 채팅 턴 잠금 기한보다 짧아야 합니다(`TurnLockPolicy`). 기한을 늘리지
        않으므로, 넘긴 턴을 끊지 않으면 같은 채팅의 다음 턴과 겹칩니다."""
        self._stream = stream
        self._wire = wire
        self._turn_timeout = turn_timeout_seconds
        self._watch_seconds = watch_seconds
        self._tasks: set[asyncio.Task[None]] = set()
        self._draining = False

    @property
    def draining(self) -> bool:
        return self._draining

    @property
    def running(self) -> int:
        return len(self._tasks)

    def start(self, events: AsyncGenerator[TurnEvent, None], *, turn_id: str, chat_id: str) -> None:
        """태스크를 만들어 레지스트리에 넣습니다. 끝나면 스스로 빠집니다 — 성공·실패·취소 전부."""
        if self._draining:
            raise DrainingError("종료 중이라 새 턴을 받지 않습니다")
        task = asyncio.create_task(self._run(events, turn_id, chat_id), name=f"turn:{turn_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """등록된 태스크가 전부 끝날 때까지 기다립니다. 취소하지 않고, 새로 안 받습니다."""
        self._draining = True
        pending = set(self._tasks)
        logger.info("드레인을 시작합니다: 남은 턴=%d", len(pending))
        if pending:
            await asyncio.wait(pending)
        logger.info("드레인을 마쳤습니다")

    async def _run(
        self, events: AsyncGenerator[TurnEvent, None], turn_id: str, chat_id: str
    ) -> None:
        watcher = asyncio.create_task(
            self._watch(turn_id, cast(asyncio.Task[None], asyncio.current_task()))
        )
        try:
            await self._relay_within_limit(events, turn_id, chat_id)
        except asyncio.CancelledError:
            # 감시가 낸 취소만 삼킵니다. 종료가 낸 취소는 그대로 올립니다.
            if not watcher.done() or watcher.cancelled():
                raise
            logger.info("중지를 보고 턴을 끊었습니다: turn_id=%s", turn_id)
        finally:
            watcher.cancel()

    async def _relay_within_limit(
        self, events: AsyncGenerator[TurnEvent, None], turn_id: str, chat_id: str
    ) -> None:
        """턴 전체에 상한을 겁니다. 승인으로 멈춘 턴은 스트림이 거기서 끝나 사람을 기다리는 시간이 안 듭니다."""
        started = time.monotonic()
        try:
            async with asyncio.timeout(self._turn_timeout):
                await self._relay(events, turn_id)
        except TimeoutError as error:
            logger.warning(
                "턴이 상한을 넘겨 끊었습니다: chat_id=%s turn_id=%s elapsed_ms=%d %s",
                chat_id,
                turn_id,
                (time.monotonic() - started) * 1000,
                failure_where(error),
            )
            with suppress(Exception):
                await self._append(turn_id, TurnFailed(DomainError(TURN_TIMED_OUT)))

    async def _watch(self, turn_id: str, run: asyncio.Task[None]) -> None:
        while True:
            await asyncio.sleep(self._watch_seconds)
            try:
                cancelled = await self._stream.is_cancelled(turn_id)
            except Exception as error:
                # 다음 주기에 다시 봅니다. 사건 사이에도 취소를 보니 중지가 영영 묻히지는 않습니다.
                logger.debug(
                    "취소 키를 보지 못했습니다: turn_id=%s error_type=%s %s",
                    turn_id,
                    type(error).__name__,
                    failure_where(error),
                )
                continue
            if cancelled:
                run.cancel()
                return

    async def _relay(self, events: AsyncGenerator[TurnEvent, None], turn_id: str) -> None:
        try:
            async with aclosing(events) as source:
                async for event in source:
                    if await self._stream.is_cancelled(turn_id):
                        logger.info("중지를 봤습니다: turn_id=%s", turn_id)
                        return
                    if not await self._append(turn_id, event):
                        return
        except Exception as exc:
            # 사건 하나 못 내고 터진 자리입니다(락·DB). 스트림은 살아 있으니 종료 프레임을
            # 남겨서 server 가 5분 침묵을 기다리지 않게 합니다.
            logger.error(
                "턴이 사건 밖에서 실패했습니다: turn_id=%s error_type=%s %s",
                turn_id,
                type(exc).__name__,
                failure_where(exc),
            )
            cause = exc if isinstance(exc, DomainError) else DomainError(str(exc))
            with suppress(Exception):
                await self._append(turn_id, TurnFailed(cause))

    async def _append(self, turn_id: str, event: TurnEvent) -> bool:
        """썼으면 참입니다. 못 썼으면 여기서 로그 하나를 남기고 거짓입니다 — `error` 프레임을
        쓰려는 시도도 안 합니다. 쓸 수 없어서 온 자리이고, 워치독이 굳힙니다."""
        name, data = self._wire(event)
        try:
            await self._stream.append(turn_id, name, data)
        except Exception as error:
            logger.error(
                "프레임을 스트림에 쓰지 못했습니다: turn_id=%s event=%s error_type=%s %s",
                turn_id,
                name,
                type(error).__name__,
                failure_where(error),
            )
            return False
        return True
