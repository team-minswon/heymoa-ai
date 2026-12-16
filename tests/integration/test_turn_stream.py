"""`ValkeyTurnStream` — 실제 Valkey 에 쓴 엔트리를 되읽습니다.

server 가 `XRANGE` 로 읽는 모양(필드 둘, 순서, TTL)이 계약이라 파이프라인이 실제로 그렇게
쓰는지는 컨테이너에서만 보입니다.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress

import pytest
import redis.asyncio as valkey

from heymoa.application.interfaces.chat.turn_stream import CancelNotice
from heymoa.infrastructure.persistence.valkey.turn_stream import (
    CANCEL_CHANNEL,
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


async def test_취소_키가_선_턴만_server_시각과_함께_돌려준다(
    stream: ValkeyTurnStream, client: valkey.Redis
) -> None:
    """옛 server 의 값 `1` 도 취소입니다. 시각이 아니라 지연만 못 잽니다."""
    await client.set(cancel_key(TURN_ID), "1762675200000", ex=TTL_SECONDS)
    await client.set(cancel_key("0K9TURN000002"), "1", ex=TTL_SECONDS)

    found = await stream.cancelled_among([TURN_ID, "0K9TURN000002", "0K9TURN000003"])

    assert found == {TURN_ID: 1762675200000, "0K9TURN000002": None}
    assert await stream.cancelled_among([]) == {}


async def test_조용한_채널에서도_구독이_명령_상한에_끊기지_않고_알림을_받는다(
    valkey_url: str, client: valkey.Redis
) -> None:
    """운영 풀은 명령 상한(`socket_timeout`)이 있습니다. 구독 대기가 그 상한에 걸리면 알림을 못 받습니다."""
    strict = valkey.Redis.from_url(valkey_url, decode_responses=True, socket_timeout=0.3)
    stream = ValkeyTurnStream(strict, ttl_seconds=TTL_SECONDS, maxlen=20_000)
    notices = stream.cancel_notices()
    try:
        first = asyncio.ensure_future(anext(notices))

        async def subscribed() -> None:
            # 구독이 실패하면 `first` 가 먼저 끝납니다. 그 예외를 그대로 드러냅니다.
            while await client.pubsub_numsub(CANCEL_CHANNEL) == [(CANCEL_CHANNEL, 0)]:  # noqa: ASYNC110
                if first.done():
                    first.result()
                await asyncio.sleep(0.05)

        await asyncio.wait_for(subscribed(), timeout=3)
        await asyncio.sleep(0.8)  # 명령 상한보다 길게 조용합니다
        await client.publish(CANCEL_CHANNEL, "깨진 본문")
        await client.publish(
            CANCEL_CHANNEL, '{"turnId":"0K9TURN000001","cancelledAt":1762675200000}'
        )

        assert await asyncio.wait_for(first, timeout=3) == CancelNotice(TURN_ID, 1762675200000)
    finally:
        first.cancel()
        with suppress(asyncio.CancelledError, StopAsyncIteration):
            await first
        await notices.aclose()
        await strict.aclose()


async def test_append_는_쓰면_참이다(stream: ValkeyTurnStream) -> None:
    assert await stream.append(TURN_ID, "token", "{}") is True


async def test_취소_키가_서면_append_는_안_쓰고_거짓이다(
    stream: ValkeyTurnStream, client: valkey.Redis
) -> None:
    """확인과 쓰기가 한 왕복입니다. 따로 물으면 사건마다 왕복이 둘이고, 그 사이에 선 취소는 못 봅니다."""
    await client.set(cancel_key(TURN_ID), "1", ex=TTL_SECONDS)

    written = await stream.append(TURN_ID, "token", "{}")

    assert (written, await client.exists(stream_key(TURN_ID))) == (False, 0)
