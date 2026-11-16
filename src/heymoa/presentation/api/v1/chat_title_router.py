"""채팅 제목. 첫 질문·답으로 제목 하나를 동기로 돌려줍니다(APP-1430).

짓지 못하면 빈 제목 대신 422 입니다. server 는 그때 임시 제목을 유지합니다.
"""

import logging

from fastapi import Depends

from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import ChatTitlesDep, check_internal_token
from heymoa.presentation.schemas.chat_title import ChatTitleRequest, ChatTitleResponse
from heymoa.presentation.schemas.errors import ErrorResponse

__all__ = ["router"]

logger = logging.getLogger(__name__)

router = internal_router(tags=["AgentChats"], dependencies=[Depends(check_internal_token)])


@router.post(
    "/agent-chats/titles",
    operation_id="createAgentChatTitle",
    summary="첫 질문·답으로 채팅 제목 짓기",
    response_model=ChatTitleResponse,
    responses={
        422: {
            "model": ErrorResponse,
            "description": "제목을 짓지 못했다(`TITLE_UNAVAILABLE`). 임시 제목을 유지한다",
        }
    },
)
async def create_title(payload: ChatTitleRequest, titles: ChatTitlesDep) -> ChatTitleResponse:
    """질문·답 본문은 개인정보라 로그에는 길이만 남깁니다."""
    logger.info(
        "채팅 제목 요청을 받았습니다: question_chars=%d answer_chars=%d",
        len(payload.question),
        len(payload.answer),
    )
    return ChatTitleResponse(title=await titles.title(payload.question, payload.answer))
