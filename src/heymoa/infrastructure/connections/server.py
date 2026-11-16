"""heymoa-server 입니다. 내부 토큰을 싣는 클라이언트 하나를 어댑터들이 나눠 씁니다."""

from contextlib import AsyncExitStack

import httpx

from heymoa.infrastructure.config.settings import ServerSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER

__all__ = ["ServerConnection", "build_server_client"]


class ServerConnection(Connection):
    client: httpx.AsyncClient

    def __init__(self, settings: ServerSettings) -> None:
        self._settings = settings

    async def open(self, stack: AsyncExitStack) -> None:
        self.client = await stack.enter_async_context(build_server_client(self._settings))


def build_server_client(settings: ServerSettings) -> httpx.AsyncClient:
    """**외부 provider 와 클라이언트를 공유하지 않습니다.** 공유하면 내부 토큰이 남의 호스트로 나갈 길이 생깁니다."""
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=settings.timeout_seconds,
        headers={INTERNAL_TOKEN_HEADER: settings.internal_token.get_secret_value()},
    )
