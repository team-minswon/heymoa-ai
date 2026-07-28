"""라우트가 의존을 받는 자리.

**라우트는 `Request`에서 값을 꺼내지 않습니다.** 시그니처가 무엇에 의존하는지 말해야
읽는 사람이 라우트 하나만 보고 알 수 있고, 테스트가 `app.dependency_overrides`로
갈아끼울 수 있습니다.
"""

from typing import Annotated

from fastapi import Depends, Request

from heymoa_ai.application.ports.queue import AnalysisQueue
from heymoa_ai.application.use_cases.send_chat_message import SendChatMessage
from heymoa_ai.domain.ports.chat import ApprovalRegistry
from heymoa_ai.infrastructure.config import ServerSettings
from heymoa_ai.presentation.services import Services

__all__ = [
    "ApprovalsDep",
    "QueueDep",
    "SendChatMessageDep",
    "ServerSettingsDep",
    "get_approvals",
    "get_queue",
    "get_send_chat_message",
    "get_server_settings",
    "get_services",
]


def get_services(request: Request) -> Services:
    """`lifespan`이 담아둔 것을 꺼냅니다. **여기가 `app.state`를 아는 유일한 곳입니다.**"""
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]


def get_server_settings(services: ServicesDep) -> ServerSettings:
    return services.server


def get_queue(services: ServicesDep) -> AnalysisQueue:
    return services.queue


def get_approvals(services: ServicesDep) -> ApprovalRegistry:
    return services.approvals


def get_send_chat_message(services: ServicesDep) -> SendChatMessage:
    return services.send_chat_message


ServerSettingsDep = Annotated[ServerSettings, Depends(get_server_settings)]
QueueDep = Annotated[AnalysisQueue, Depends(get_queue)]
ApprovalsDep = Annotated[ApprovalRegistry, Depends(get_approvals)]
SendChatMessageDep = Annotated[SendChatMessage, Depends(get_send_chat_message)]
