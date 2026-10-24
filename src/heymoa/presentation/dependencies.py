"""라우트가 의존을 받는 자리. `app.state`를 아는 곳은 여기뿐입니다.

라우트는 `Request`에서 값을 꺼내지 않습니다. 시그니처가 무엇에 의존하는지 말해야 라우트
하나만 보고 읽히고, 테스트가 갈아끼울 수 있습니다.
"""

from typing import Annotated

from fastapi import Depends, Request

from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.presentation.services import Services

__all__ = [
    "STATE_KEY",
    "ChatDep",
    "ChatTitlesDep",
    "PromptsDep",
    "TurnRunServiceDep",
    "get_services",
]

STATE_KEY = "services"


async def get_services(request: Request) -> Services:
    services: Services = getattr(request.app.state, STATE_KEY)
    return services


ServicesDep = Annotated[Services, Depends(get_services)]


async def get_chat(services: ServicesDep) -> ChatMessageService:
    return services.chat


async def get_turns(services: ServicesDep) -> TurnRunService:
    return services.turns


ChatDep = Annotated[ChatMessageService, Depends(get_chat)]
TurnRunServiceDep = Annotated[TurnRunService, Depends(get_turns)]


async def get_prompts(services: ServicesDep) -> PromptVersionService:
    return services.prompts


PromptsDep = Annotated[PromptVersionService, Depends(get_prompts)]


async def get_titles(services: ServicesDep) -> ChatTitleService:
    return services.titles


ChatTitlesDep = Annotated[ChatTitleService, Depends(get_titles)]
