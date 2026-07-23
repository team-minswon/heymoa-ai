"""agent 채팅 엔드포인트.

**응답이 SSE라 실패를 상태 코드로 못 알립니다.** 헤더가 나간 뒤에 컨텍스트 조회나 LLM이
죽으면 `error` 이벤트로 스트림 안에서 끝냅니다 — 계약이 그렇게 정했습니다.
"""

import logging
from collections.abc import AsyncIterator

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse

from heymoa_ai.application.errors import NOT_FOUND
from heymoa_ai.presentation.api import internal_router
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
    request: Request,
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
    if not request.app.state.approvals.resolve(chatId, approvalId, payload.decision):
        # **계약이 404 본문을 `ErrorResponse`(`{code, message}`)로 정했습니다.**
        # `HTTPException`을 그냥 던지면 FastAPI 기본 `{detail}`이 나가서, server가
        # 이 엔드포인트의 에러 모델대로 파싱하지 못합니다. 400 경로가 `ErrorResponse`로
        # 나가는 것과 맞춥니다.
        body = ErrorResponse(code=NOT_FOUND, message="대기 중인 승인 요청이 없습니다")
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=body.model_dump())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _frames(events: AsyncIterator[object]) -> AsyncIterator[str]:
    async for event in events:
        yield to_sse(to_wire(event))  # type: ignore[arg-type]


__all__ = ["router"]
