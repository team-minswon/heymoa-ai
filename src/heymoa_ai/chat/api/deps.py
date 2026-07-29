"""채팅 라우트가 의존을 받는 자리.

분석 쪽과 나눠 두는 이유는 [`analysis/api/deps.py`](../../analysis/api/deps.py)에 있습니다.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from heymoa_ai.chat.application.send_chat_message import SendChatMessage
from heymoa_ai.chat.domain.ports import ApprovalRegistry

__all__ = ["ApprovalsDep", "ChatServices", "SendChatMessageDep", "get_services"]

STATE_KEY = "chat_services"


@dataclass(frozen=True, slots=True)
class ChatServices:
    approvals: ApprovalRegistry
    """**엔드포인트 둘이 같은 인스턴스를 봐야 합니다.** SSE가 `wait`하고 승인 API가
    `resolve`합니다. 요청마다 새로 만들면 승인이 영영 안 풀립니다."""
    send_chat_message: SendChatMessage


def get_services(request: Request) -> ChatServices:
    services: ChatServices = getattr(request.app.state, STATE_KEY)
    return services


ServicesDep = Annotated[ChatServices, Depends(get_services)]


def get_approvals(services: ServicesDep) -> ApprovalRegistry:
    return services.approvals


def get_send_chat_message(services: ServicesDep) -> SendChatMessage:
    return services.send_chat_message


ApprovalsDep = Annotated[ApprovalRegistry, Depends(get_approvals)]
SendChatMessageDep = Annotated[SendChatMessage, Depends(get_send_chat_message)]
