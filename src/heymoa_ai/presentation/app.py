"""FastAPI 앱.

내부 전용이라 CORS 미들웨어를 붙이지 않습니다. 브라우저는 heymoa-server를 거쳐서만 옵니다.
인증도 없습니다. 서비스 간 인증은 이번 범위에서 빠졌습니다(상위 스펙 §2).

**조립은 여기서 하지 않습니다.** `compose`가 인자로 들어옵니다. 그래서 이 파일에
테스트용 갈아끼우기 구멍이 없고, 테스트는 자기 조립 함수를 넘깁니다.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.api import agent_chats, analyses, health
from heymoa_ai.presentation.di import Compose, compose
from heymoa_ai.presentation.errors import hide_default_422, validation_error_handler

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 형식입니다. 로그 수집기가 없어서 JSON으로 가면 읽기만 나빠집니다."""


def create_app(settings: Settings | None = None, *, build: Compose = compose) -> FastAPI:
    """`build`가 유일한 갈아끼우기 자리입니다. 프로덕션 기본값이 `di.compose`입니다."""
    settings = settings or Settings()
    # 레벨을 따로 세우는 이유 — `basicConfig`는 루트에 핸들러가 이미 있으면 아무것도 안 합니다.
    # pytest가 핸들러를 붙여둔 상태에서도 레벨은 적용돼야 합니다.
    # 지금은 진입점이 `create_app` 하나뿐이라 이걸로 충분합니다. 채팅 agent 때문에
    # 이 함수를 거치지 않는 워커나 CLI가 생기면, 그쪽엔 로그 설정이 없어서 이 방식이 깨집니다.
    logging.basicConfig(format=LOG_FORMAT)
    logging.getLogger().setLevel(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        async with build(settings) as services:
            app.state.services = services
            yield

    app = FastAPI(
        title="Heymoa AI Internal API",
        version="1.0.0",
        description="heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다.",
        lifespan=lifespan,
    )
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    hide_default_422(app)
    app.include_router(health.router)
    app.include_router(analyses.router)
    app.include_router(agent_chats.router)
    return app


app = create_app()
