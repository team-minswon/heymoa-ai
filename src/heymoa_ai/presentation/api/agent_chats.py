"""agent 채팅 엔드포인트.

**응답이 SSE라 실패를 상태 코드로 못 알립니다.** 헤더가 나간 뒤에 컨텍스트 조회나 LLM이
죽으면 `error` 이벤트로 스트림 안에서 끝냅니다 — 계약이 그렇게 정했습니다.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, AsyncIterator

import anyio
from fastapi import Response, status
from fastapi.responses import JSONResponse, StreamingResponse

from heymoa_ai.application.errors import NOT_FOUND
from heymoa_ai.domain.entities.chat import ChatTurnEvent
from heymoa_ai.presentation.api import internal_router
from heymoa_ai.presentation.deps import ApprovalsDep, SendChatMessageDep
from heymoa_ai.presentation.mappers.chat_events import to_wire
from heymoa_ai.presentation.schemas.agent_chats import (
    AgentChatMessageRequest,
    ResolveToolApprovalRequest,
)
from heymoa_ai.presentation.schemas.chat_events import to_sse
from heymoa_ai.presentation.schemas.errors import ErrorResponse

logger = logging.getLogger(__name__)

router = internal_router(tags=["AgentChats"])

MEDIA_TYPE = "text/event-stream"

# 계약 ../docs develop/MVP1/contracts/asyncapi-server-ai.yml keepalive 절 — server의 유휴
# read timeout이 60초라 계약이 15초 이하로 정했습니다. 상한과 같은 값이라 여유가 없습니다.
KEEPALIVE_INTERVAL_SECONDS = 15.0

HEADERS = {
    "Cache-Control": "no-cache",
    # 리버스 프록시가 응답을 버퍼링하면 토큰이 한꺼번에 도착해 스트리밍의 의미가 없어집니다.
    #
    # **다만 지금 이 응답 앞에는 프록시가 없습니다.** heymoa-server가 사설 IP로 우리를 직접
    # 부릅니다. 실제로 nginx를 지나는 구간은 heymoa-server → 브라우저 쪽이고, APP-229에서
    # 거기가 버퍼링돼 챗봇 답변이 통째로 도착하는 장애가 났습니다 — 이 헤더가 한 홉 어긋난
    # 곳에 붙어 있어서 아무 일도 못 했습니다.
    #
    # 그래도 지웁니다가 아니라 남깁니다. 우리 앞에 프록시가 생기면 그때 필요하고, 비용이 없습니다.
    "X-Accel-Buffering": "no",
}


@router.post(
    "/agent-chats/{chatId}/messages",
    operation_id="sendAgentChatMessage",
    summary="agent 채팅 메시지 전송 (SSE 스트림 응답)",
    response_class=StreamingResponse,
    responses={200: {"content": {MEDIA_TYPE: {"schema": {"type": "string"}}}}},
)
async def send_message(
    chatId: str,  # noqa: N803 — 계약이 camelCase입니다
    payload: AgentChatMessageRequest,
    send: SendChatMessageDep,
) -> StreamingResponse:
    # 메시지 본문과 toolCredentials는 남기지 않습니다. 전자는 개인정보, 후자는 비밀입니다.
    logger.info(
        "채팅 턴을 받았습니다: chat_id=%s scope=%s kind=%s tools=%s",
        chatId,
        payload.scope,
        payload.chatKind,
        sorted(payload.toolCredentials),
    )
    return StreamingResponse(
        _frames(send(payload.to_turn(chatId))),
        media_type=MEDIA_TYPE,
        headers=HEADERS,
    )


@router.post(
    "/agent-chats/{chatId}/approvals/{approvalId}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="resolveToolApproval",
    summary="쓰기 도구 승인/거절 (interrupt 재개)",
    responses={404: {"model": ErrorResponse, "description": "대기 중인 승인 요청 없음"}},
)
async def resolve_approval(
    chatId: str,  # noqa: N803 — 계약이 camelCase입니다
    approvalId: str,  # noqa: N803
    payload: ResolveToolApprovalRequest,
    approvals: ApprovalsDep,
) -> Response:
    """대기 중인 SSE 스트림을 깨웁니다.

    **타임아웃이 만료된 `approvalId`는 404입니다.** 레지스트리가 만료 시점에 지웁니다 —
    안 지우면 늦게 온 승인이 아무 일도 안 하면서 204를 받습니다.
    """
    logger.info(
        "승인 결정을 받았습니다: chat_id=%s approval_id=%s decision=%s",
        chatId,
        approvalId,
        payload.decision,
    )
    if not approvals.resolve(chatId, approvalId, payload.decision):
        # **계약이 404 본문을 `ErrorResponse`(`{code, message}`)로 정했습니다.**
        # `HTTPException`을 그냥 던지면 FastAPI 기본 `{detail}`이 나가서, server가
        # 이 엔드포인트의 에러 모델대로 파싱하지 못합니다. 400 경로가 `ErrorResponse`로
        # 나가는 것과 맞춥니다.
        body = ErrorResponse(code=NOT_FOUND, message="대기 중인 승인 요청이 없습니다")
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=body.model_dump())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


KEEPALIVE_FRAME = ": keepalive\n\n"


class _Source:
    """소스에서 하나씩 꺼내되 **타임아웃에 소스를 취소하지 않습니다.**

    `asyncio.wait_for(anext(...))`를 쓰면 타임아웃이 pending `__anext__` 태스크를
    취소하고, 그 `CancelledError`가 승인 interrupt를 기다리는 소스 제너레이터로 전파돼
    턴이 죽습니다. `asyncio.wait({task}, timeout=...)`은 태스크를 취소하지 않습니다.
    """

    def __init__(self, events: AsyncIterator[ChatTurnEvent]) -> None:
        self._iterator = aiter(events)
        self._pending: asyncio.Task[ChatTurnEvent] | None = None

    async def next(self, idle_seconds: float) -> ChatTurnEvent | None:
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

        수동 태스크 관리라 바깥 `async for`가 주던 전파(소스 `finally`의 Lock 해제·승인
        정리)가 없습니다. pending을 회수하고, yield에 멈춰 있어 pending이 없더라도
        소스를 명시적으로 `aclose`해 소스의 `finally`가 그 자리에서 돌게 합니다.

        **shield가 필요합니다.** 구형 ASGI(<2.4) 절단은 취소 스코프 **안**에서 이 정리를
        돌립니다. level-triggered 취소는 스코프 안 모든 await에서 `CancelledError`를 다시
        내서 정리를 완주 전에 끊습니다.
        """
        with anyio.CancelScope(shield=True):
            # pending 회수와 소스 aclose가 서로를 막지 않게 감쌉니다.
            try:
                if self._pending is not None:
                    self._pending.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await self._pending
            finally:
                if isinstance(self._iterator, AsyncGenerator):
                    await self._iterator.aclose()


async def _frames(events: AsyncIterator[ChatTurnEvent]) -> AsyncGenerator[str, None]:
    """이벤트 사이가 비면 SSE comment keepalive를 흘려 연결을 살려 둡니다."""
    source = _Source(events)
    try:
        while True:
            try:
                event = await source.next(KEEPALIVE_INTERVAL_SECONDS)
            except StopAsyncIteration:
                return
            yield KEEPALIVE_FRAME if event is None else to_sse(to_wire(event))
    finally:
        await source.aclose()


__all__ = ["router"]
