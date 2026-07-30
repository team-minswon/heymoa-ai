"""SSE 프레이밍과 keepalive.

계약이 정한 것 셋입니다.

- 프레임은 `event: <이름>` + `data: <JSON>`입니다
- 이벤트가 뜸하면 comment(`: keepalive`)를 15초 이하로 흘립니다. server의 유휴 read
  timeout이 60초라 이보다 뜸하면 대기 중 스트림이 끊깁니다
- 반드시 `message_end` 또는 `error`로 끝냅니다. 종료 이벤트 없이 닫히면 server가 그
  스트림을 실패로 처리합니다
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, AsyncIterator

import anyio

from heymoa.application.dto.turn_events import TurnEvent
from heymoa.application.policies.failures import code_of
from heymoa.presentation.schemas.events import FAILED, AnyChatEvent, ErrorEvent, to_wire

__all__ = ["KEEPALIVE_FRAME", "KEEPALIVE_INTERVAL_SECONDS", "MEDIA_TYPE", "frames", "to_frame"]

logger = logging.getLogger(__name__)

MEDIA_TYPE = "text/event-stream"

KEEPALIVE_INTERVAL_SECONDS = 15.0
"""계약의 상한과 같은 값이라 여유가 없습니다. 늘리려면 server의 read timeout을 같이 봅니다."""

KEEPALIVE_FRAME = ": keepalive\n\n"
"""comment는 이벤트가 아니라 web으로 흘러가지 않습니다. server가 받는 자리에서 소비합니다."""


def to_frame(event: AnyChatEvent) -> str:
    """비운 값은 안 싣습니다. 계약이 optional로 둔 것을 `null`로 보내면 server가 빈 값을
    저장합니다.
    """
    return f"event: {event.event}\ndata: {event.model_dump_json(exclude_none=True)}\n\n"


class _Source:
    """소스에서 하나씩 꺼내되 **타임아웃에 소스를 취소하지 않습니다.**

    취소하면 그것이 승인을 기다리는 소스까지 전파돼 턴이 죽습니다. keepalive를 흘리려고
    잠깐 기다린 것이 턴을 끝내면 안 됩니다.
    """

    def __init__(self, events: AsyncIterator[TurnEvent]) -> None:
        self._iterator = aiter(events)
        self._pending: asyncio.Task[TurnEvent] | None = None

    async def next(self, idle_seconds: float) -> TurnEvent | None:
        """다음 이벤트, 또는 그 시간 안에 아무것도 안 오면 `None`입니다.

        소스가 끝나면 `StopAsyncIteration`이 그대로 올라갑니다.
        """
        if self._pending is None:
            self._pending = asyncio.ensure_future(anext(self._iterator))
        done, _ = await asyncio.wait({self._pending}, timeout=idle_seconds)
        if not done:
            return None
        task, self._pending = self._pending, None
        return task.result()

    async def aclose(self) -> None:
        """클라이언트가 끊었을 때 소스를 반드시 정리합니다.

        대기 중인 것을 회수하고, 없더라도 소스를 명시적으로 닫습니다. 소스의 뒷정리(락
        해제·승인 정리)가 그 자리에서 돌아야 하기 때문입니다.

        **shield가 필요합니다.** 절단이 이 정리를 취소 스코프 안에서 돌리는 경우가 있고,
        그러면 정리가 완주 전에 끊깁니다.
        """
        with anyio.CancelScope(shield=True):
            # 회수와 소스 닫기가 서로를 막지 않게 감쌉니다.
            try:
                if self._pending is not None:
                    self._pending.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await self._pending
            finally:
                if isinstance(self._iterator, AsyncGenerator):
                    await self._iterator.aclose()


async def frames(events: AsyncIterator[TurnEvent]) -> AsyncGenerator[str]:
    """사건을 프레임으로 바꾸고, 사이가 비면 keepalive를 흘립니다.

    **어떻게 끝나든 마지막 프레임은 종료 이벤트입니다.** 그것 없이 연결이 닫히면 server가
    스트림을 실패로 처리하고 사용자는 이유를 못 봅니다.
    """
    source = _Source(events)
    try:
        while True:
            try:
                event = await source.next(KEEPALIVE_INTERVAL_SECONDS)
            except StopAsyncIteration:
                return
            yield KEEPALIVE_FRAME if event is None else to_frame(to_wire(event))
    except Exception as exc:  # noqa: BLE001 — 무엇이 터져도 스트림은 닫아 줘야 합니다.
        # 여기 오는 것은 사건으로 안 바뀐 실패입니다. 락이나 DB가 죽으면 첫 사건도 못 받고
        # 이 자리로 옵니다. 헤더가 이미 나가서 상태 코드로는 못 알립니다.
        logger.exception("스트림이 사건 밖에서 실패했습니다")
        yield to_frame(ErrorEvent(code=code_of(exc), message=str(exc) or FAILED))
    finally:
        await source.aclose()
