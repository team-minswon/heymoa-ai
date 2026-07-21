"""FastAPI 앱.

내부 전용이다 — CORS 미들웨어를 붙이지 않는다. 브라우저는 heymoa-server만 거쳐서 온다.
인증도 없다: 서비스 간 인증은 이번 범위에서 제외됐다(상위 스펙 §2).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.db import create_engine, create_session_factory
from heymoa_ai.presentation.api import health


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """커넥션 풀의 수명을 앱 수명에 묶는다.

    엔진 생성은 커넥션을 열지 않으므로 DB가 죽어 있어도 기동은 된다 — 의도한 것이다.
    """
    engine = create_engine(app.state.settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    try:
        yield
    finally:
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="Heymoa AI Internal API",
        version="1.0.0",
        description="heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다.",
        lifespan=lifespan,
    )
    app.state.settings = settings or Settings()
    app.include_router(health.router)
    return app


app = create_app()
