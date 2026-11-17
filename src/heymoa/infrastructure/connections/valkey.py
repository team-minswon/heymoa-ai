"""Valkey 연결입니다. 턴 스트림 · 잠금 · 하트비트가 같은 풀을 씁니다."""

from contextlib import AsyncExitStack

import redis.asyncio as valkey

from heymoa.infrastructure.config.settings import StreamSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.persistence.valkey.client import create_valkey

__all__ = ["ValkeyConnection"]


class ValkeyConnection(Connection):
    client: valkey.Redis

    def __init__(self, settings: StreamSettings) -> None:
        self._settings = settings

    async def open(self, stack: AsyncExitStack) -> None:
        self.client = create_valkey(self._settings)
        stack.push_async_callback(self.client.aclose)
