"""FastAPI 앱을 만듭니다.

내부 전용이라 CORS를 붙이지 않습니다. 브라우저는 heymoa-server를 거쳐서만 옵니다.

무엇을 쓸지는 부르는 쪽이 넣어 줍니다. 그래서 이 파일은 어떤 구현도 모릅니다.
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from heymoa.presentation.api import LAB_ROUTERS, ROUTERS
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.exception_handlers import install
from heymoa.presentation.services import Services

__all__ = ["DESCRIPTION", "TITLE", "VERSION", "Open", "create_app"]

type Open = Callable[[], AbstractAsyncContextManager[Services]]
"""서비스를 열고 닫는 것입니다."""

TITLE = "Heymoa AI Internal API"
VERSION = "1.0.0"
DESCRIPTION = "heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다."


def create_app(open_services: Open, *, lab_routes: bool = False) -> FastAPI:
    """`lab_routes` 는 lab 에서만 켭니다. 끄면 lab 쓰기 경로가 라우터에 아예 없습니다."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with open_services() as services, services.turns.watching():
            setattr(app.state, STATE_KEY, services)
            yield
            # uvicorn 이 리스닝 소켓을 닫은 뒤입니다. 도는 턴을 마쳐야 자원을 닫을 수 있습니다.
            # 상한은 `TurnRunService` 가 정책(`chat_drain`)으로 갖습니다. 넘긴 턴은 종료 프레임을 쓰고 취소합니다.
            # 그동안 큐에서 새 분석을 받으면 꺼지는 태스크가 쥐게 되니 받기부터 멈춥니다.
            # 드레인 중에도 사용자 중지가 닿도록 취소 감시는 드레인을 마친 뒤 거둡니다.
            services.stop_intake()
            await services.turns.drain()

    app = FastAPI(title=TITLE, version=VERSION, description=DESCRIPTION, lifespan=lifespan)
    install(app)
    for router in (*ROUTERS, *LAB_ROUTERS) if lab_routes else ROUTERS:
        app.include_router(router)
    return app
