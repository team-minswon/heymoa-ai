"""FastAPI 앱을 만듭니다.

내부 전용이라 CORS를 붙이지 않습니다. 브라우저는 heymoa-server를 거쳐서만 옵니다.

무엇을 쓸지는 부르는 쪽이 넣어 줍니다. 그래서 이 파일은 어떤 구현도 모릅니다.
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import anyio
from fastapi import FastAPI

from heymoa.presentation.api import ROUTERS
from heymoa.presentation.dependencies import STATE_KEY
from heymoa.presentation.handlers import install
from heymoa.presentation.services import Services

__all__ = ["DESCRIPTION", "TITLE", "VERSION", "Open", "create_app"]

type Open = Callable[[], AbstractAsyncContextManager[Services]]
"""서비스를 열고 닫는 것입니다."""

TITLE = "Heymoa AI Internal API"
VERSION = "1.0.0"
DESCRIPTION = "heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다."


def create_app(open_services: Open) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with open_services() as services:
            setattr(app.state, STATE_KEY, services)
            yield
            # uvicorn 이 리스닝 소켓을 닫은 뒤입니다. 도는 턴을 마쳐야 자원을 닫을 수 있습니다.
            # 상한은 안 둡니다 — Fargate 의 stopTimeout 이 실제 상한이고 배포 설정입니다.
            # 그동안 큐에서 새 분석을 받으면 꺼지는 태스크가 쥐게 되니 받기부터 멈춥니다.
            services.stop_intake()
            services.analyses.close()
            async with anyio.create_task_group() as drains:
                drains.start_soon(services.turns.drain)
                drains.start_soon(services.analyses.drain)

    app = FastAPI(title=TITLE, version=VERSION, description=DESCRIPTION, lifespan=lifespan)
    install(app)
    for router in ROUTERS:
        app.include_router(router)
    return app
