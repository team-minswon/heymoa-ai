"""/health 200. APP-69의 성공 기준 하나."""

import pytest
from httpx import ASGITransport, AsyncClient

from heymoa_ai.platform.bootstrap.app import create_app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_health가_200을_돌려준다() -> None:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_내부_전용이라_cors_미들웨어가_없다() -> None:
    """브라우저는 heymoa-server를 거쳐서만 옵니다. CORS가 붙으면 경계가 무너진 겁니다."""
    app = create_app()
    names = {getattr(m.cls, "__name__", "") for m in app.user_middleware}
    assert "CORSMiddleware" not in names
