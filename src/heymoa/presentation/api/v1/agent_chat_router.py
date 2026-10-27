"""agent 채팅. `202` 로 끊고 프레임은 턴 스트림으로 씁니다.

검증은 전부 `202` 전에 끝납니다 — 스키마 400, 재개의 404, 자리 없음 429, 종료 중 503. 그 뒤의 실패는
스트림의 `error` 프레임이 알립니다.
"""

import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Path
from pydantic import BaseModel, Field

from heymoa.domain.value_objects.approval import ApprovalResolutionVo
from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import ChatDep, TurnRunServiceDep, check_internal_token
from heymoa.presentation.schemas.chat import AgentChatMessageRequest, ResolveToolApprovalRequest
from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = ["router"]

logger = logging.getLogger(__name__)

router = internal_router(tags=["AgentChats"], dependencies=[Depends(check_internal_token)])

type ChatId = Annotated[str, Path(alias="chatId", description="채팅 세션 id (13자 TSID)")]
type ApprovalId = Annotated[str, Path(alias="approvalId", description="승인 id (13자 TSID)")]
"""경로는 계약이 camelCase로 고정했고 코드는 snake_case로 씁니다. 별칭이 그 사이를 잇습니다."""

ACCEPTED = 202


class AgentChatAccepted(BaseModel):
    heartbeat_supported: bool = Field(alias="heartbeatSupported")
    heartbeat_token: UUID | None = Field(default=None, alias="heartbeatToken")


REFUSED: dict[int | str, dict[str, Any]] = {
    429: {
        "model": ErrorResponse,
        "description": "동시 턴 자리가 다 찼다(`CAPACITY`). `Retry-After` 초 뒤에 다시",
    },
    503: {"model": ErrorResponse, "description": "종료 중이라 새 턴을 받지 않는다"},
}


@router.post(
    "/agent-chats/{chatId}/messages",
    operation_id="sendAgentChatMessage",
    summary="agent 채팅 턴 시작 (202, 프레임은 Valkey Stream)",
    status_code=ACCEPTED,
    responses=REFUSED,
    response_model=AgentChatAccepted,
)
async def send_message(
    chat_id: ChatId, payload: AgentChatMessageRequest, chat: ChatDep, turns: TurnRunServiceDep
) -> AgentChatAccepted:
    # 메시지 본문과 토큰 값은 안 남깁니다. 전자는 개인정보, 후자는 비밀입니다.
    logger.info(
        "채팅 턴을 받았습니다: chat_id=%s turn_id=%s notes=%d projects=%d tools=%s",
        chat_id,
        payload.turn_id,
        len(payload.note_ids),
        len(payload.project_ids),
        sorted(payload.tool_credentials),
    )
    token = await turns.admit(
        chat(payload.to_turn(chat_id), payload.credentials()),
        turn_id=payload.turn_id,
        chat_id=chat_id,
        language=payload.language,
    )
    return AgentChatAccepted(
        heartbeatSupported=token is not None,
        heartbeatToken=UUID(token) if token is not None else None,
    )


@router.post(
    "/agent-chats/{chatId}/approvals/{approvalId}/resolve",
    operation_id="resolveToolApproval",
    summary="쓰기 도구 승인·거절 (202, 같은 스트림에 이어 쓴다)",
    status_code=ACCEPTED,
    responses={
        404: {"model": ErrorResponse, "description": "대기 중인 승인 요청 없음"},
        **REFUSED,
    },
    response_model=AgentChatAccepted,
)
async def resolve_approval(
    chat_id: ChatId,
    approval_id: ApprovalId,
    payload: ResolveToolApprovalRequest,
    chat: ChatDep,
    turns: TurnRunServiceDep,
) -> AgentChatAccepted:
    """멈춰 있던 실행을 같은 스트림 키에 이어 씁니다. 첫 프레임은 `tool_approval_resolved`.

    멈춰 선 자리가 이 승인이 아니면 `ApprovalNotFoundError`이고, handler가 계약대로
    404로 바꿉니다. `202` 전에 판정합니다.
    """
    logger.info(
        "승인 결정을 받았습니다: chat_id=%s turn_id=%s approval_id=%s decision=%s",
        chat_id,
        payload.turn_id,
        approval_id,
        payload.decision,
    )
    events = await chat.resolve_approval(
        payload.to_turn(chat_id),
        payload.credentials(),
        ApprovalResolutionVo(approval_id, payload.decision),
    )
    token = await turns.admit(
        events, turn_id=payload.turn_id, chat_id=chat_id, language=payload.language
    )
    return AgentChatAccepted(
        heartbeatSupported=token is not None,
        heartbeatToken=UUID(token) if token is not None else None,
    )
