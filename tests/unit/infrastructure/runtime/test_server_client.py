"""server 연결의 클라이언트가 내부 토큰을 싣습니다. 어댑터는 토큰을 따로 받지 않습니다."""

from heymoa.infrastructure.config.settings import ServerSettings
from heymoa.infrastructure.connections.server import build_server_client
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER

TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다


async def test_server_클라이언트의_모든_요청에_내부_토큰이_실립니다() -> None:
    settings = ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN)

    async with build_server_client(settings) as client:
        assert client.headers[INTERNAL_TOKEN_HEADER] == TOKEN
