"""라우트가 의존을 받는 자리. `app.state`를 아는 곳은 여기뿐입니다.

라우트는 `Request`에서 값을 꺼내지 않습니다. 시그니처가 무엇에 의존하는지 말해야 라우트
하나만 보고 읽히고, 테스트가 갈아끼울 수 있습니다.
"""

from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader

from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.presentation.internal_auth import (
    INTERNAL_TOKEN_HEADER,
    InternalAuth,
    InternalTokenRejectedError,
)
from heymoa.presentation.services import Services

__all__ = [
    "STATE_KEY",
    "ChatDep",
    "ChatTitlesDep",
    "InternalSearchDep",
    "PromptsDep",
    "TurnRunServiceDep",
    "check_internal_token",
    "get_services",
    "require_internal_token",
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


async def get_internal_search(services: ServicesDep) -> InternalSearchService:
    return services.internal_search


InternalSearchDep = Annotated[InternalSearchService, Depends(get_internal_search)]


_token_header = APIKeyHeader(
    name=INTERNAL_TOKEN_HEADER, scheme_name="InternalToken", auto_error=False
)
"""문서에 보안 스키마로 나갑니다. 항상 막는 경로에만 붙입니다."""


async def get_auth(services: ServicesDep) -> InternalAuth:
    return services.auth


AuthDep = Annotated[InternalAuth, Depends(get_auth)]


async def require_internal_token(
    request: Request, auth: AuthDep, provided: Annotated[str | None, Security(_token_header)]
) -> None:
    """토큰이 맞지 않으면 설정과 상관없이 막습니다. 새 경로가 처음부터 씁니다."""
    reason = auth.find_rejection(provided)
    if reason is not None:
        auth.report_rejected(_route_of(request), reason, True)
        raise InternalTokenRejectedError(reason)


async def check_internal_token(request: Request, auth: AuthDep) -> None:
    """설정을 켰을 때만 막고, 꺼져 있으면 보고만 합니다. 헤더 없이 부르던 기존 경로가 씁니다."""
    reason = auth.find_rejection(request.headers.get(INTERNAL_TOKEN_HEADER))
    if reason is None:
        return
    auth.report_rejected(_route_of(request), reason, auth.enforced)
    if auth.enforced:
        raise InternalTokenRejectedError(reason)


def _route_of(request: Request) -> str:
    """경로 템플릿입니다. 실제 경로를 쓰면 채팅 id 마다 지표 계열이 갈립니다."""
    route = request.scope.get("route")
    return str(getattr(route, "path", request.url.path))
