"""`ValkeyLiveEvents` — 실제 Valkey 에서 pending·claim·ack·재발행이 도는가."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
import redis.asyncio as valkey

from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.persistence.live_events import (
    GROUP,
    ValkeyLiveEvents,
    encode_ended,
    encode_transcript,
    stream_key,
)

NOTE = parse_tsid("0K9GVJT2C4Q2A")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")
AT = datetime(2026, 9, 28, 9, 0, tzinfo=UTC)


@pytest.fixture
async def client(valkey_url: str) -> AsyncIterator[valkey.Redis]:
    connection = valkey.Redis.from_url(valkey_url, decode_responses=True)
    await connection.flushdb()
    try:
        yield connection
    finally:
        await connection.aclose()


def _segment(sequence: int) -> CommittedSegment:
    return CommittedSegment(SEGMENT, sequence, f"발화 {sequence}", AT)


async def test_읽기는_ack_전까지_같은_사건을_다시_주고_ack_뒤에는_안_준다(
    client: valkey.Redis,
) -> None:
    events = ValkeyLiveEvents(client, consumer="a", stale_claim_seconds=60)
    await client.xadd(stream_key(NOTE), encode_transcript(_segment(1)))
    await client.xadd(stream_key(NOTE), encode_ended(1))

    first = await events.read_batch(NOTE)
    again = await events.read_batch(NOTE)
    await events.acknowledge(NOTE, [event.id for event in first])
    after = await events.read_batch(NOTE)

    assert [event.kind.value for event in first] == ["transcript", "ended"]
    assert [event.id for event in again] == [event.id for event in first]
    assert after == ()


async def test_죽은_소비자가_쥔_사건은_조용한_시간이_지나면_산_소비자가_가져간다(
    client: valkey.Redis,
) -> None:
    dead = ValkeyLiveEvents(client, consumer="dead", stale_claim_seconds=0.05)
    alive = ValkeyLiveEvents(client, consumer="alive", stale_claim_seconds=0.05)
    await client.xadd(stream_key(NOTE), encode_transcript(_segment(1)))
    held = await dead.read_batch(NOTE)

    import asyncio

    await asyncio.sleep(0.1)
    claimed = await alive.read_batch(NOTE)

    assert [event.id for event in claimed] == [event.id for event in held]
    pending = await client.xpending_range(stream_key(NOTE), GROUP, "-", "+", 10)
    assert [entry["consumer"] for entry in pending] == ["alive"]


async def test_살아_있는_소비자의_사건은_뺏지_않는다(client: valkey.Redis) -> None:
    first = ValkeyLiveEvents(client, consumer="first", stale_claim_seconds=60)
    second = ValkeyLiveEvents(client, consumer="second", stale_claim_seconds=60)
    await client.xadd(stream_key(NOTE), encode_transcript(_segment(1)))

    await first.read_batch(NOTE)
    stolen = await second.read_batch(NOTE)

    assert stolen == ()


async def test_재발행은_전사_줄_단위로_reprocess_표시를_달고_노트를_pending_집합에_올린다(
    client: valkey.Redis,
) -> None:
    events = ValkeyLiveEvents(client, consumer="a", stale_claim_seconds=60)

    await events.publish_reprocess(NOTE, [_segment(3), _segment(4)])
    read = await events.read_batch(NOTE)

    assert [(e.segment.sequence, e.reprocess) for e in read if e.segment] == [(3, True), (4, True)]
    assert await events.pending_note_ids() == (NOTE,)
    await events.acknowledge(NOTE, [e.id for e in read])
    assert await events.read_batch(NOTE) == ()
    assert await events.pending_note_ids() == ()


async def test_모양이_틀린_사건은_건너뛰고_나머지를_준다(client: valkey.Redis) -> None:
    events = ValkeyLiveEvents(client, consumer="a", stale_claim_seconds=60)
    await client.xadd(stream_key(NOTE), {"kind": "transcript", "sequence": "x"})
    await client.xadd(stream_key(NOTE), encode_transcript(_segment(2)))

    read = await events.read_batch(NOTE)
    pending = await client.xpending_range(stream_key(NOTE), GROUP, "-", "+", 10)

    assert [e.segment.sequence for e in read if e.segment] == [2]
    assert len(pending) == 1


async def test_다른_소비자가_쥔_사건이_있으면_빈_읽기가_pending_표식을_지우지_않는다(
    client: valkey.Redis,
) -> None:
    """쥔 소비자가 ack 전에 죽으면 표식만이 이 노트를 다시 찾는 길입니다."""
    holder = ValkeyLiveEvents(client, consumer="holder", stale_claim_seconds=60)
    other = ValkeyLiveEvents(client, consumer="other", stale_claim_seconds=60)
    await holder.publish_reprocess(NOTE, [_segment(3)])
    await holder.read_batch(NOTE)

    assert await other.read_batch(NOTE) == ()
    assert await other.pending_note_ids() == (NOTE,)


async def test_그룹에_남은_사건이_없으면_빈_읽기가_pending_표식을_지운다(
    client: valkey.Redis,
) -> None:
    events = ValkeyLiveEvents(client, consumer="a", stale_claim_seconds=60)
    await events.publish_reprocess(NOTE, [_segment(3)])
    read = await events.read_batch(NOTE)
    await events.acknowledge(NOTE, [e.id for e in read])

    await events.read_batch(NOTE)

    assert await events.pending_note_ids() == ()
