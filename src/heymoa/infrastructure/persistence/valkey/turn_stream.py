"""`TurnStream` 의 Valkey 구현. 스트림 하나가 턴 하나입니다."""

import json
import logging
from collections.abc import AsyncGenerator, Collection, Mapping

import redis.asyncio as valkey

from heymoa.application.dto.turn_lease import CURRENT_TURN_EXECUTION, CURRENT_TURN_LEASE
from heymoa.application.interfaces.turn_stream import CancelNotice, TurnStream
from heymoa.infrastructure.persistence.valkey.turn_heartbeat import heartbeat_key
from heymoa.infrastructure.persistence.valkey.turn_lock import writer_key

__all__ = ["CANCEL_CHANNEL", "KEY_PREFIX", "ValkeyTurnStream", "cancel_key", "stream_key"]

logger = logging.getLogger(__name__)

KEY_PREFIX = "heymoa:turn:"
"""server 와 같아야 합니다. 계약(`asyncapi-server-ai.yml`)의 채널 주소가 정본이고
`tests/unit/infrastructure/persistence/test_turn_stream.py` 가 대조합니다."""


CANCEL_CHANNEL = "heymoa:turn-cancel"
"""server 가 취소 키를 세운 뒤 턴 id 를 알리는 채널입니다. 계약의 `agentChatTurnCancel` 주소가 정본입니다."""

_LISTEN_SECONDS = 1.0
"""구독 연결에서 한 번 기다리는 상한입니다. 풀의 명령 상한(`socket_timeout`)을 대신하므로
조용한 채널에서도 읽기가 시간 초과로 끊기지 않습니다."""

_EPOCH_MS_FLOOR = 10**12
"""이보다 작은 값은 시각이 아닙니다 — 옛 server 는 키 값을 `1` 로 세웠습니다."""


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

    async def cancelled_among(self, turn_ids: Collection[str]) -> Mapping[str, int | None]:
        ids = list(turn_ids)
        if not ids:
            return {}
        values = await self._client.mget([cancel_key(turn_id) for turn_id in ids])
        return {
            turn_id: _epoch_ms(value)
            for turn_id, value in zip(ids, values, strict=True)
            if value is not None
        }

    async def cancel_notices(self) -> AsyncGenerator[CancelNotice, None]:
        # 구독은 풀에서 연결 하나를 따로 뭅니다. 명령 연결과 섞이지 않습니다.
        async with self._client.pubsub(ignore_subscribe_messages=True) as pubsub:
            await pubsub.subscribe(CANCEL_CHANNEL)
            while True:
                message = await pubsub.get_message(timeout=_LISTEN_SECONDS)
                if message is None or message.get("type") != "message":
                    continue
                notice = _notice(message.get("data"))
                if notice is not None:
                    yield notice


def _epoch_ms(value: object) -> int | None:
    try:
        number = int(str(value))
    except ValueError:
        return None
    return number if number >= _EPOCH_MS_FLOOR else None


def _notice(data: object) -> CancelNotice | None:
    """본문을 못 읽으면 버립니다. 그 턴은 주기 확인이 키로 줍습니다."""
    try:
        body = json.loads(str(data))
        turn_id = body["turnId"]
    except (ValueError, KeyError, TypeError):
        logger.debug("취소 알림 본문을 읽지 못해 버립니다")
        return None
    if not isinstance(turn_id, str) or not turn_id:
        return None
    return CancelNotice(turn_id, _epoch_ms(body.get("cancelledAt")))
