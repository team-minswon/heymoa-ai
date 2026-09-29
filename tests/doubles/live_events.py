"""노트별 사건 스트림의 메모리 대역입니다. ack 전까지는 다시 읽힙니다."""

from collections.abc import Sequence

from heymoa.application.dto.live.events import LiveEvent, LiveEventKind
from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.events import LiveEvents


class FakeLiveEvents(LiveEvents):
    def __init__(self) -> None:
        self._streams: dict[Tsid, list[LiveEvent]] = {}
        self._acked: set[tuple[Tsid, str]] = set()
        self.published: list[tuple[Tsid, tuple[CommittedSegment, ...]]] = []
        self._next = 0
        self._pending_notes: set[Tsid] = set()

    def add_transcript(
        self, note_id: Tsid, segment: CommittedSegment, *, reprocess: bool = False
    ) -> str:
        return self._append(note_id, LiveEventKind.TRANSCRIPT, segment=segment, reprocess=reprocess)

    def add_ended(self, note_id: Tsid, boundary_sequence: int) -> str:
        return self._append(note_id, LiveEventKind.ENDED, boundary_sequence=boundary_sequence)

    def add_reprocess(self, note_id: Tsid, from_sequence: int, to_sequence: int) -> str:
        return self._append(
            note_id,
            LiveEventKind.REPROCESS,
            from_sequence=from_sequence,
            to_sequence=to_sequence,
        )

    async def read_batch(self, note_id: Tsid) -> tuple[LiveEvent, ...]:
        events = tuple(
            event
            for event in self._streams.get(note_id, ())
            if (note_id, event.id) not in self._acked
        )
        if not events:
            self._pending_notes.discard(note_id)
        return events

    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        return tuple(sorted(self._pending_notes, key=str))

    async def acknowledge(self, note_id: Tsid, event_ids: Sequence[str]) -> None:
        self._acked.update((note_id, event_id) for event_id in event_ids)

    async def publish_reprocess(self, note_id: Tsid, segments: Sequence[CommittedSegment]) -> None:
        self.published.append((note_id, tuple(segments)))
        for segment in segments:
            self.add_transcript(note_id, segment, reprocess=True)

    def mark_pending(self, note_id: Tsid) -> None:
        """서버가 이 노트의 스트림에 발행하며 pending 집합에도 올린 것을 흉내 냅니다."""
        self._pending_notes.add(note_id)

    def pending(self, note_id: Tsid) -> tuple[str, ...]:
        return tuple(
            event.id
            for event in self._streams.get(note_id, ())
            if (note_id, event.id) not in self._acked
        )

    def _append(self, note_id: Tsid, kind: LiveEventKind, **fields: object) -> str:
        self._next += 1
        event_id = f"{self._next}-0"
        self._streams.setdefault(note_id, []).append(
            LiveEvent(event_id, note_id, kind, **fields)  # type: ignore[arg-type]
        )
        # 서버도 발행할 때 노트를 pending 집합에 올립니다(APP-737).
        self._pending_notes.add(note_id)
        return event_id
