"""라우트가 의존을 받는 자리. `app.state`를 아는 곳은 여기뿐입니다.

라우트는 `Request`에서 값을 꺼내지 않습니다. 시그니처가 무엇에 의존하는지 말해야 라우트
하나만 보고 읽히고, 테스트가 갈아끼울 수 있습니다.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader

from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.presentation.app_state import AppState
from heymoa.presentation.internal_auth import (
    INTERNAL_TOKEN_HEADER,
    InternalAuth,
    InternalTokenRejectedError,
)

__all__ = [
    "STATE_KEY",
    "ChatDep",
    "ChatTitlesDep",
    "InternalSearchDep",
    "PromptsDep",
    "TurnRunServiceDep",
    "check_internal_token",
    "get_app_state",
    "require_internal_token",
]

STATE_KEY = "app_state"


async def get_app_state(request: Request) -> AppState:
    state: AppState = getattr(request.app.state, STATE_KEY)
    return state


AppStateDep = Annotated[AppState, Depends(get_app_state)]


def _part[T](pick: Callable[[AppState], T]) -> Callable[[AppState], Awaitable[T]]:
    """상태에서 하나를 꺼내는 의존입니다. 라우트는 묶음 전체가 아니라 쓰는 것만 받습니다."""

    async def get(state: AppStateDep) -> T:
        return pick(state)

    return get


ChatDep = Annotated[ChatMessageService, Depends(_part(lambda state: state.chat))]
TurnRunServiceDep = Annotated[TurnRunService, Depends(_part(lambda state: state.turns))]
PromptsDep = Annotated[PromptVersionService, Depends(_part(lambda state: state.prompts))]
ChatTitlesDep = Annotated[ChatTitleService, Depends(_part(lambda state: state.titles))]
InternalSearchDep = Annotated[
    InternalSearchService, Depends(_part(lambda state: state.internal_search))
]
AuthDep = Annotated[InternalAuth, Depends(_part(lambda state: state.auth))]


_token_header = APIKeyHeader(
    name=INTERNAL_TOKEN_HEADER, scheme_name="InternalToken", auto_error=False
)
"""문서에 보안 스키마로 나갑니다. 항상 막는 경로에만 붙입니다."""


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
