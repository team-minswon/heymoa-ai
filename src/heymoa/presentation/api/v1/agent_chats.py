"""agent 채팅. 응답이 SSE라 실패를 상태 코드로 못 알립니다.

헤더가 나간 뒤에 컨텍스트 조회나 모델이 죽으면 `error` 이벤트로 스트림 안에서 끝냅니다.
계약이 그렇게 정했습니다.
"""

import logging
from typing import Annotated

from fastapi import Path, status
from fastapi.responses import StreamingResponse

from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import ApproveDep, ChatDep
from heymoa.presentation.schemas.chat import AgentChatMessageRequest, ResolveToolApprovalRequest
from heymoa.presentation.schemas.errors import ErrorResponse
from heymoa.presentation.sse import MEDIA_TYPE, frames

__all__ = ["HEADERS", "router"]

logger = logging.getLogger(__name__)

router = internal_router(tags=["AgentChats"])

type ChatId = Annotated[str, Path(alias="chatId", description="채팅 세션 id (13자 TSID)")]
type ApprovalId = Annotated[str, Path(alias="approvalId", description="승인 id (13자 TSID)")]
"""경로는 계약이 camelCase로 고정했고 코드는 snake_case로 씁니다. 별칭이 그 사이를 잇습니다."""

HEADERS = {
    "Cache-Control": "no-cache",
    # 리버스 프록시가 응답을 버퍼링하면 토큰이 한꺼번에 도착해 스트리밍의 뜻이 없어집니다.
    #
    # 지금 이 응답 앞에는 프록시가 없습니다. heymoa-server가 사설 IP로 우리를 직접
    # 부릅니다. 그래도 남깁니다. 우리 앞에 프록시가 생기면 그때 필요하고 비용이 없습니다.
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
    chat_id: ChatId, payload: AgentChatMessageRequest, chat: ChatDep
) -> StreamingResponse:
    # 메시지 본문과 토큰 값은 안 남깁니다. 전자는 개인정보, 후자는 비밀입니다.
    logger.info(
        "채팅 턴을 받았습니다: chat_id=%s scope=%s kind=%s tools=%s",
        chat_id,
        payload.scope,
        payload.chat_kind,
        sorted(payload.tool_credentials),
    )
    events = chat(payload.to_turn(chat_id), payload.credentials())
    return StreamingResponse(frames(events), media_type=MEDIA_TYPE, headers=HEADERS)


@router.post(
    "/agent-chats/{chatId}/approvals/{approvalId}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="resolveToolApproval",
    summary="쓰기 도구 승인·거절 (interrupt 재개)",
    responses={404: {"model": ErrorResponse, "description": "대기 중인 승인 요청 없음"}},
)
async def resolve_approval(
    chat_id: ChatId,
    approval_id: ApprovalId,
    payload: ResolveToolApprovalRequest,
    approve: ApproveDep,
) -> None:
    """기다리는 스트림을 깨웁니다.

    **도구 실행을 기다리지 않습니다.** 부르는 쪽의 read timeout이 10초이고 결과는 열려
    있는 SSE로 갑니다. 이 응답은 중계했다는 뜻일 뿐입니다.

    스트림이 이미 끝났거나 대기 시간이 지난 승인은 `ApprovalNotFoundError`이고,
    handler가 계약대로 404로 바꿉니다.
    """
    logger.info(
        "승인 결정을 받았습니다: chat_id=%s approval_id=%s decision=%s",
        chat_id,
        approval_id,
        payload.decision,
    )
    await approve(chat_id, approval_id, payload.decision)
