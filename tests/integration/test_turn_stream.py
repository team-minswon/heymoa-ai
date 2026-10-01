"""`ValkeyTurnStream` — 실제 Valkey 에 쓴 엔트리를 되읽습니다.

server 가 `XRANGE` 로 읽는 모양(필드 둘, 순서, TTL)이 계약이라 파이프라인이 실제로 그렇게
쓰는지는 컨테이너에서만 보입니다.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
import redis.asyncio as valkey

from heymoa.infrastructure.persistence.turn_stream import (
    ValkeyTurnStream,
    cancel_key,
    stream_key,
)

TTL_SECONDS = 600
TURN_ID = "0K9TURN000001"


@pytest.fixture
async def client(valkey_url: str) -> AsyncIterator[valkey.Redis]:
    connection = valkey.Redis.from_url(valkey_url, decode_responses=True)
    await connection.flushdb()
    try:
        yield connection
    finally:
        await connection.aclose()


@pytest.fixture
def stream(client: valkey.Redis) -> ValkeyTurnStream:
    return ValkeyTurnStream(client, ttl_seconds=TTL_SECONDS, maxlen=20_000)


async def test_append_둘이_순서대로_필드_둘로_남는다(
    stream: ValkeyTurnStream, client: valkey.Redis
) -> None:
    await stream.append(TURN_ID, "message_start", '{"chatId":"c"}')
    await stream.append(TURN_ID, "token", '{"delta":"안녕"}')

    entries = await client.xrange(stream_key(TURN_ID))

    assert [fields for _, fields in entries or []] == [
        {"event": "message_start", "data": '{"chatId":"c"}'},
        {"event": "token", "data": '{"delta":"안녕"}'},
    ]


async def test_append_이_TTL_을_건다(stream: ValkeyTurnStream, client: valkey.Redis) -> None:
    await stream.append(TURN_ID, "token", "{}")

    ttl = await client.ttl(stream_key(TURN_ID))

    assert 0 < ttl <= TTL_SECONDS


async def test_두_번째_append_가_TTL_을_다시_건다(
    stream: ValkeyTurnStream, client: valkey.Redis
) -> None:
    """`XADD` 는 TTL 을 안 갱신합니다. 매번 `EXPIRE` 를 같이 보내야 도는 턴이 안 사라집니다."""
    await stream.append(TURN_ID, "token", "{}")
    await client.expire(stream_key(TURN_ID), 5)
    await asyncio.sleep(1.1)

    await stream.append(TURN_ID, "token", "{}")

    assert await client.ttl(stream_key(TURN_ID)) > 5


async def test_취소_키가_없으면_거짓이다(stream: ValkeyTurnStream) -> None:
    assert await stream.is_cancelled(TURN_ID) is False


async def test_취소_키를_세우면_참이다(stream: ValkeyTurnStream, client: valkey.Redis) -> None:
    await client.set(cancel_key(TURN_ID), "1", ex=TTL_SECONDS)

    assert await stream.is_cancelled(TURN_ID) is True


async def test_append_는_쓰면_참이다(stream: ValkeyTurnStream) -> None:
    assert await stream.append(TURN_ID, "token", "{}") is True


async def test_취소_키가_서면_append_는_안_쓰고_거짓이다(
    stream: ValkeyTurnStream, client: valkey.Redis
) -> None:
    """확인과 쓰기가 한 왕복입니다. 따로 물으면 사건마다 왕복이 둘이고, 그 사이에 선 취소는 못 봅니다."""
    await client.set(cancel_key(TURN_ID), "1", ex=TTL_SECONDS)

    written = await stream.append(TURN_ID, "token", "{}")

    assert (written, await client.exists(stream_key(TURN_ID))) == (False, 0)
