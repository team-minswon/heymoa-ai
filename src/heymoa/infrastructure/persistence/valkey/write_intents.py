"""바깥 쓰기의 의도를 Valkey 에 한 번만 적습니다."""

import redis.asyncio as valkey

from heymoa.application.interfaces.write_intents import WriteIntents

__all__ = ["ValkeyWriteIntents"]

_PREFIX = "heymoa:write-intent:"


class ValkeyWriteIntents(WriteIntents):
    def __init__(self, client: valkey.Redis, ttl_seconds: int) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds

    async def claim(self, key: str) -> bool:
        return bool(await self._client.set(f"{_PREFIX}{key}", "1", nx=True, ex=self._ttl_seconds))
