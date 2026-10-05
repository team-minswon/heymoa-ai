"""`TurnStream` 의 Valkey 구현. 스트림 하나가 턴 하나입니다."""

import redis.asyncio as valkey

from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION, CURRENT_TURN_LEASE
from heymoa.application.interfaces.turn_stream import TurnStream
from heymoa.infrastructure.persistence.turn_heartbeat import heartbeat_key
from heymoa.infrastructure.persistence.turn_lock import writer_key

__all__ = ["KEY_PREFIX", "ValkeyTurnStream", "cancel_key", "stream_key"]

KEY_PREFIX = "heymoa:turn:"
"""server 와 같아야 합니다. 계약(`asyncapi-server-ai.yml`)의 채널 주소가 정본이고
`tests/unit/infrastructure/persistence/test_turn_stream.py` 가 대조합니다."""


def stream_key(turn_id: str) -> str:
    return f"{KEY_PREFIX}{turn_id}"


def cancel_key(turn_id: str) -> str:
    return f"{stream_key(turn_id)}:cancel"


_APPEND = """
if ARGV[6] ~= '' and redis.call('GET', KEYS[4]) ~= ARGV[6] then return 0 end
if ARGV[5] ~= '' and redis.call('GET', KEYS[3]) ~= ARGV[5] then return 0 end
if redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
redis.call('XADD', KEYS[1], 'MAXLEN', '~', ARGV[1], '*', 'event', ARGV[2], 'data', ARGV[3])
redis.call('EXPIRE', KEYS[1], ARGV[4])
return 1
"""
"""중지 확인 · 쓰기 · 수명을 한 왕복에 합니다. `XADD` 는 TTL 을 안 갱신해서 `EXPIRE` 를 같이 보냅니다."""


class ValkeyTurnStream(TurnStream):
    def __init__(self, client: valkey.Redis, *, ttl_seconds: int, maxlen: int) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds
        self._maxlen = maxlen
        self._append = client.register_script(_APPEND)

    async def append(self, turn_id: str, event: str, data: str) -> bool:
        execution = CURRENT_TURN_EXECUTION.get()
        lease = execution.lease if execution is not None else CURRENT_TURN_LEASE.get()
        if lease is not None:
            lease.require_live()
        token = lease.token if lease is not None else ""
        written = await self._append(
            keys=[
                stream_key(turn_id),
                cancel_key(turn_id),
                writer_key(turn_id),
                heartbeat_key(turn_id),
            ],
            args=[
                self._maxlen,
                event,
                data,
                self._ttl_seconds,
                token,
                execution.token if execution is not None else "",
            ],
        )
        return int(written) == 1

    async def is_cancelled(self, turn_id: str) -> bool:
        found = await self._client.exists(cancel_key(turn_id))
        return int(found) == 1
