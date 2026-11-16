"""FastAPI 앱을 만듭니다.

내부 전용이라 CORS를 붙이지 않습니다. 브라우저는 heymoa-server를 거쳐서만 옵니다.

무엇을 쓸지는 부르는 쪽이 넣어 줍니다. 그래서 이 파일은 어떤 구현도 모릅니다.
"""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from heymoa.presentation.api import LAB_ROUTERS, ROUTERS
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.exception_handlers import install
from heymoa.presentation.services import Services

__all__ = ["DESCRIPTION", "TITLE", "VERSION", "Stage", "create_app"]

type Stage = Callable[[], AbstractAsyncContextManager[None]]
"""기동 때 열고 종료 때 닫는 한 단계입니다. 무엇을 여는지는 부르는 쪽이 압니다."""

TITLE = "Heymoa AI Internal API"
VERSION = "1.0.0"
DESCRIPTION = "heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다."


def create_app(
    stages: Sequence[Stage], services: Callable[[], Services], *, lab_routes: bool = False
) -> FastAPI:
    """단계를 순서대로 열고 역순으로 닫는 앱입니다.

    Args:
        stages: 기동 순서대로 놓은 단계. 종료는 이 역순입니다.
        services: 단계를 다 연 뒤 라우트가 쓸 서비스를 꺼냅니다.
        lab_routes: lab 에서만 켭니다. 끄면 lab 쓰기 경로가 라우터에 아예 없습니다.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            for stage in stages:
                await stack.enter_async_context(stage())
            setattr(app.state, STATE_KEY, services())
            yield

    app = FastAPI(title=TITLE, version=VERSION, description=DESCRIPTION, lifespan=lifespan)
    install(app)
    for router in (*ROUTERS, *LAB_ROUTERS) if lab_routes else ROUTERS:
        app.include_router(router)
    return app
