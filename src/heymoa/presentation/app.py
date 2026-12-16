"""FastAPI 앱을 만듭니다."""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager

from fastapi import APIRouter, FastAPI

from heymoa.presentation.api import HEALTH_ROUTERS, LAB_ROUTERS, ROUTERS
from heymoa.presentation.app_state import AppState
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.exception_handlers import install

__all__ = ["DESCRIPTION", "TITLE", "VERSION", "Stage", "create_app"]

type Stage = Callable[[], AbstractAsyncContextManager[None]]
"""기동 때 열고 종료 때 닫는 한 단계입니다."""

TITLE = "Heymoa AI Internal API"
VERSION = "1.0.0"
DESCRIPTION = "heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다."


def create_app(
    stages: Sequence[Stage],
    app_state: Callable[[], AppState] | None,
    *,
    lab_routes: bool = False,
) -> FastAPI:
    """단계를 순서대로 열고 역순으로 닫는 앱을 만듭니다.

    Args:
        stages: 기동 때 열 단계입니다.
        app_state: 라우트가 쓸 상태를 만드는 함수입니다. 단계를 다 연 뒤 부릅니다. 없으면 헬스 체크만 엽니다.
        lab_routes: 켜면 lab 쓰기 경로를 붙입니다.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            for stage in stages:
                await stack.enter_async_context(stage())
            if app_state is not None:
                setattr(app.state, STATE_KEY, app_state())
            yield

    app = FastAPI(title=TITLE, version=VERSION, description=DESCRIPTION, lifespan=lifespan)
    install(app)
    for router in _routers(app_state, lab_routes=lab_routes):
        app.include_router(router)
    return app


def _routers(
    app_state: Callable[[], AppState] | None, *, lab_routes: bool
) -> tuple[APIRouter, ...]:
    """앱에 붙일 라우터를 고릅니다. 상태가 없으면 헬스 체크만 엽니다."""
    if app_state is None:
        return HEALTH_ROUTERS
    return (*ROUTERS, *LAB_ROUTERS) if lab_routes else ROUTERS
