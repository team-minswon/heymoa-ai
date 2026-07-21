"""FastAPI 앱.

내부 전용이다 — CORS 미들웨어를 붙이지 않는다. 브라우저는 heymoa-server만 거쳐서 온다.
인증도 없다: 서비스 간 인증은 이번 범위에서 제외됐다(상위 스펙 §2).
"""

from fastapi import FastAPI

from heymoa_ai.presentation.api import health


def create_app() -> FastAPI:
    app = FastAPI(
        title="Heymoa AI Internal API",
        version="1.0.0",
        description="heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다.",
    )
    app.include_router(health.router)
    return app


app = create_app()
