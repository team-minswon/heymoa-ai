"""`TurnStream` 의 Valkey 구현. 스트림 하나가 턴 하나입니다."""

import redis.asyncio as valkey

from heymoa.application.interfaces.turn_stream import TurnStream

__all__ = ["KEY_PREFIX", "ValkeyTurnStream", "cancel_key", "stream_key"]

KEY_PREFIX = "heymoa:turn:"
"""server 와 같아야 합니다. 계약(`asyncapi-server-ai.yml`)의 채널 주소가 정본이고
`tests/unit/infrastructure/persistence/test_turn_stream.py` 가 대조합니다."""


def stream_key(turn_id: str) -> str:
    return f"{KEY_PREFIX}{turn_id}"


def cancel_key(turn_id: str) -> str:
    return f"{stream_key(turn_id)}:cancel"


class ValkeyTurnStream(TurnStream):
    def __init__(self, client: valkey.Redis, *, ttl_seconds: int, maxlen: int) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds
        self._maxlen = maxlen

    async def append(self, turn_id: str, event: str, data: str) -> None:
        # `XADD` 는 TTL 을 안 갱신합니다. 둘을 파이프라인 하나로 보내야 왕복이 하나입니다.
        key = stream_key(turn_id)
        async with self._client.pipeline(transaction=False) as pipe:
            pipe.xadd(key, {"event": event, "data": data}, maxlen=self._maxlen, approximate=True)
            pipe.expire(key, self._ttl_seconds)
            await pipe.execute()

    async def is_cancelled(self, turn_id: str) -> bool:
        found = await self._client.exists(cancel_key(turn_id))
        return int(found) == 1
