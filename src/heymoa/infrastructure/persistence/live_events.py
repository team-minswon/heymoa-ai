"""`LiveEvents` 의 Valkey Streams 구현. 노트마다 스트림 하나, 소비자 그룹 하나입니다.

채널 주소와 필드 이름은 서버 임시 브랜치와 맞춘 뒤 `asyncapi-server-ai.yml` 에 미러합니다.
"""

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import redis.asyncio as valkey
from redis.exceptions import ResponseError

from heymoa.application.dto.live.events import LiveEvent, LiveEventKind
from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.events import LiveEvents

__all__ = [
    "GROUP",
    "KEY_PREFIX",
    "PENDING_KEY",
    "ValkeyLiveEvents",
    "decode_event",
    "encode_ended",
    "encode_reprocess",
    "encode_transcript",
    "stream_key",
]

logger = logging.getLogger(__name__)

type Fields = dict[
    str | bytes | bytearray | memoryview | int | float,
    str | bytes | bytearray | memoryview | int | float,
]
"""스트림 필드입니다. 클라이언트가 받는 넓은 타입 그대로입니다."""

KEY_PREFIX = "heymoa:live:"
GROUP = "heymoa-ai"
PENDING_KEY = "heymoa:live:pending"
"""다시 넣은 전사가 남아 있을 수 있는 노트의 집합입니다. 스트림 키와 접두어가 같습니다."""
_READ_COUNT = 500
_GROUP_CACHE = 4096
"""그룹을 만든 것으로 기억할 스트림 수입니다. 회의 수에 비례해 늘지 않게 자릅니다."""
"""한 번에 읽는 사건 수입니다. 서버 전사 페이지 상한과 같습니다."""


def stream_key(note_id: Tsid) -> str:
    return f"{KEY_PREFIX}{note_id.to_string()}"


def encode_transcript(segment: CommittedSegment, *, reprocess: bool = False) -> Fields:
    return {
        "kind": LiveEventKind.TRANSCRIPT.value,
        "sequence": str(segment.sequence),
        "segmentId": segment.segment_id.to_string(),
        "text": segment.text,
        "finalizedAt": segment.finalized_at.isoformat(),
        "reprocess": "1" if reprocess else "0",
    }


def encode_ended(boundary_sequence: int) -> Fields:
    return {"kind": LiveEventKind.ENDED.value, "boundarySequence": str(boundary_sequence)}


def encode_reprocess(from_sequence: int, to_sequence: int) -> Fields:
    return {
        "kind": LiveEventKind.REPROCESS.value,
        "fromSequence": str(from_sequence),
        "toSequence": str(to_sequence),
    }


def decode_event(note_id: Tsid, event_id: str, fields: Mapping[Any, Any]) -> LiveEvent:
    """스트림 필드를 사건으로 옮깁니다. 모양이 틀리면 `ValueError` 입니다."""
    kind = LiveEventKind(str(fields["kind"]))
    if kind is LiveEventKind.TRANSCRIPT:
        segment = CommittedSegment(
            parse_tsid(str(fields["segmentId"])),
            int(fields["sequence"]),
            str(fields["text"]),
            datetime.fromisoformat(str(fields["finalizedAt"])),
        )
        return LiveEvent(event_id, note_id, kind, segment, reprocess=fields.get("reprocess") == "1")
    if kind is LiveEventKind.ENDED:
        return LiveEvent(event_id, note_id, kind, boundary_sequence=int(fields["boundarySequence"]))
    return LiveEvent(
        event_id,
        note_id,
        kind,
        from_sequence=int(fields["fromSequence"]),
        to_sequence=int(fields["toSequence"]),
    )


class ValkeyLiveEvents(LiveEvents):
    def __init__(self, client: valkey.Redis, *, consumer: str, stale_claim_seconds: float) -> None:
        self._client = client
        self._consumer = consumer
        self._stale_ms = int(stale_claim_seconds * 1000)
        self._groups: dict[str, None] = {}
        """소비자 그룹을 만든 스트림입니다. 넘치면 오래 넣은 것부터 버리고, 버린 스트림은
        다음 읽기에서 그룹을 한 번 더 만들어 볼 뿐입니다(BUSYGROUP)."""

    async def read_batch(self, note_id: Tsid) -> tuple[LiveEvent, ...]:
        key = stream_key(note_id)
        await self._ensure_group(key)
        # 죽은 소비자가 쥔 것을 먼저 가져오고, 내 pending 과 새 것을 읽습니다.
        await self._client.xautoclaim(
            key, GROUP, self._consumer, self._stale_ms, "0-0", count=_READ_COUNT, justid=True
        )
        pending = await self._client.xreadgroup(
            GROUP, self._consumer, {key: "0"}, count=_READ_COUNT
        )
        fresh = await self._client.xreadgroup(GROUP, self._consumer, {key: ">"}, count=_READ_COUNT)
        entries = [entry for _, batch in (*pending, *fresh) for entry in batch]
        if not entries:
            await self._settle_pending_mark(note_id, key)
        return tuple(await self._decoded(note_id, key, entries))

    async def _settle_pending_mark(self, note_id: Tsid, key: str) -> None:
        """내게 읽을 것이 없어도 그룹 전체에 남은 사건이 있으면 표식을 되살립니다.

        빈 읽기는 이 소비자의 사정일 뿐입니다. 다른 소비자가 쥔 사건을 두고 표식을 지우면
        그 소비자가 ack 전에 죽을 때 이 노트를 다시 찾을 길이 없습니다. 먼저 지우고 나서
        보므로, 그 사이 발행된 사건은 발행 쪽의 SADD 가 다시 올립니다.
        """
        member = note_id.to_string()
        await self._client.srem(PENDING_KEY, member)
        held = await self._client.xpending(key, GROUP)
        groups = await self._client.xinfo_groups(key)
        lag = next((group.get("lag") for group in groups if group.get("name") == GROUP), 0)
        if held.get("pending", 0) or lag:
            await self._client.sadd(PENDING_KEY, member)

    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        members = await self._client.smembers(PENDING_KEY)
        return tuple(sorted((parse_tsid(str(member)) for member in members), key=str))

    async def acknowledge(self, note_id: Tsid, event_ids: Sequence[str]) -> None:
        if event_ids:
            await self._client.xack(stream_key(note_id), GROUP, *event_ids)

    async def publish_reprocess(self, note_id: Tsid, segments: Sequence[CommittedSegment]) -> None:
        key = stream_key(note_id)
        async with self._client.pipeline(transaction=False) as pipe:
            for segment in segments:
                pipe.xadd(key, encode_transcript(segment, reprocess=True))
            pipe.sadd(PENDING_KEY, note_id.to_string())
            await pipe.execute()

    async def _ensure_group(self, key: str) -> None:
        if key in self._groups:
            return
        try:
            await self._client.xgroup_create(key, GROUP, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise
        self._groups[key] = None
        while len(self._groups) > _GROUP_CACHE:
            del self._groups[next(iter(self._groups))]

    async def _decoded(
        self, note_id: Tsid, key: str, entries: Sequence[tuple[str, Mapping[Any, Any]]]
    ) -> list[LiveEvent]:
        events: dict[str, LiveEvent] = {}
        malformed: list[str] = []
        for event_id, fields in entries:
            try:
                events[event_id] = decode_event(note_id, event_id, fields)
            except (KeyError, ValueError):
                malformed.append(event_id)
        if malformed:
            # 모양이 틀린 사건은 pending 에 남기면 그 노트가 영영 막힙니다. 전사는 정합성
            # 폴링이 REST 로 다시 채우므로 ack 하고 지나갑니다.
            await self._client.xack(key, GROUP, *malformed)
            logger.warning(
                "모양이 틀린 실시간 사건을 ack 하고 건너뜁니다: count=%d", len(malformed)
            )
        return [events[event_id] for event_id in sorted(events, key=_stream_order)]


def _stream_order(event_id: str) -> tuple[int, int]:
    milliseconds, sequence = event_id.split("-")
    return int(milliseconds), int(sequence)
