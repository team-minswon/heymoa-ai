"""agent 채팅 엔드포인트.

**응답이 SSE라 실패를 상태 코드로 못 알립니다.** 헤더가 나간 뒤에 컨텍스트 조회나 LLM이
죽으면 `error` 이벤트로 스트림 안에서 끝냅니다 — 계약이 그렇게 정했습니다.
"""

import logging
from collections.abc import AsyncIterator

from fastapi import Request
from fastapi.responses import StreamingResponse

from heymoa_ai.presentation.api import internal_router
from heymoa_ai.presentation.mappers.chat_events import to_wire
from heymoa_ai.presentation.schemas.agent_chats import AgentChatMessageRequest
from heymoa_ai.presentation.schemas.chat_events import to_sse

logger = logging.getLogger(__name__)

router = internal_router(tags=["AgentChats"])

MEDIA_TYPE = "text/event-stream"

HEADERS = {
    "Cache-Control": "no-cache",
    # nginx가 기본으로 응답을 버퍼링해서 토큰이 한꺼번에 도착합니다. 스트리밍의 의미가 없어집니다.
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
    request: Request,
) -> StreamingResponse:
    # 메시지 본문과 toolCredentials는 남기지 않습니다. 전자는 개인정보, 후자는 비밀입니다.
    logger.info(
        "채팅 턴을 받았습니다: chat_id=%s scope=%s kind=%s tools=%s",
        chatId,
        payload.scope,
        payload.chatKind,
        sorted(payload.toolCredentials),
    )
    send = request.app.state.send_chat_message
    return StreamingResponse(
        _frames(send(payload.to_turn(chatId))),
        media_type=MEDIA_TYPE,
        headers=HEADERS,
    )


async def _frames(events: AsyncIterator[object]) -> AsyncIterator[str]:
    async for event in events:
        yield to_sse(to_wire(event))  # type: ignore[arg-type]


__all__ = ["router"]
