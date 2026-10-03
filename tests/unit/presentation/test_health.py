"""liveness probe와 앱의 경계 조건. 계약 밖이라 배포가 쓰는 것입니다."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from heymoa.presentation.api.health import router


def _app() -> FastAPI:
    """lifespan을 안 엽니다. DB도 LLM도 없이 돕니다."""
    app = FastAPI()
    app.include_router(router)
    return app


async def test_상태를_본문으로_알려준다() -> None:
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        assert (await client.get("/health")).json() == {"status": "ok"}
