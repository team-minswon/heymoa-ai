"""게이트웨이 연결의 `web_http` 가 주소와 인증을 갖습니다. 웹 검색 · 제목 어댑터는 키를 따로 받지 않습니다."""

from contextlib import AsyncExitStack

from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.connections.gateway import GatewayConnection
from heymoa.infrastructure.policies.loading import load_policies

KEY = "gateway-key"


async def test_web_http_는_게이트웨이_주소와_인증을_싣습니다() -> None:
    settings = LlmSettings(LLM_API_KEY=KEY, GATEWAY_BASE_URL="https://gateway/api/v1")
    connection = GatewayConnection(settings, load_policies())

    async with AsyncExitStack() as stack:
        await connection.open(stack)
        client = connection.web_http

        assert (str(client.base_url), client.headers["Authorization"]) == (
            "https://gateway/api/v1/",
            f"Bearer {KEY}",
        )
