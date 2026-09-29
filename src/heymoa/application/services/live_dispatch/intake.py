"""이번 tick 이 한 노트에서 무엇을 들 것인가 — 스트림의 사건인가, REST 로 읽은 페이지인가.

스트림이 있으면 사건이 먼저입니다. 대기 칸에서 다시 넣은 전사가 있으면 그것을 들고, 없으면
서버가 발행한 새 전사를 워터마크 다음부터 이어지는 만큼 듭니다. 이어지지 않거나(발행 유실)
정합성 주기가 됐으면 REST 로 읽습니다. 스트림을 안 쓰는 환경에서는 REST 뿐입니다.

**한 sequence 는 PROCESSED 시도 하나에만 듭니다**(`is_covered`). 다시 든 줄이 이미 처리됐으면
처리 없이 ack 하고, 같은 줄이 두 번 오면 하나만 들되 둘 다 ack 합니다.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.live.events import LiveEvent, LiveEventKind
from heymoa.application.dto.live.segments import CommittedSegment, SegmentPage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.live.events import LiveEvents
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.domain.value_objects.live_dispatch import is_covered, reprocess_delay_seconds

__all__ = ["Intake", "NoteIntake"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Intake:
    """이번 tick 에 들 전사와, 그 전사가 온 사건들입니다."""

    page: SegmentPage
    events: tuple[tuple[str, int], ...] = ()
    """배치가 끝나면 ack 할 사건과 그 sequence 입니다. 같은 줄의 중복도 여기 듭니다.
    REST 로 읽었으면 비어 있습니다."""
    reprocess: bool = False
    """대기 칸에서 다시 넣은 구간입니다. 워터마크 규칙을 안 받습니다."""

    def acknowledged_up_to(self, to_sequence: int) -> tuple[str, ...]:
        """구간 끝까지의 사건만 ack 합니다. 게이트가 자른 뒤쪽은 pending 에 남습니다."""
        return tuple(event_id for event_id, sequence in self.events if sequence <= to_sequence)


@dataclass(frozen=True, slots=True)
class _Sorted:
    ended: int | None
    ended_ids: tuple[str, ...]
    reprocess_requests: tuple[LiveEvent, ...]
    reprocess_lines: tuple[LiveEvent, ...]
    fresh_lines: tuple[LiveEvent, ...]


class NoteIntake:
    def __init__(
        self,
        source: LiveSource,
        repository: LiveProgressRepository,
        events: LiveEvents | None,
        lane: LiveLanePolicy,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
    ) -> None:
        self._source = source
        self._repository = repository
        self._events = events
        self._lane = lane
        self._clock = clock
        self._monotonic = monotonic
        self._reconciled: dict[str, float] = {}
        self._relayed: dict[str, float] = {}
        self._warned: str | None = None

    def retain(self, note_ids: set[Tsid]) -> None:
        """이번 tick 의 회의만 주기 기억을 남깁니다. 끝나서 빠진 회의를 쌓아 두지 않습니다.

        빠졌다가 돌아온 회의는 기억이 없어 곧바로 정합성·relay 주기가 됩니다. 그것이 맞습니다.
        """
        kept = {str(note_id) for note_id in note_ids}
        for seen in (self._reconciled, self._relayed):
            for key in [key for key in seen if key not in kept]:
                del seen[key]

    def is_relay_due(self, note_id: Tsid) -> bool:
        """대기 칸을 다시 넣을 주기가 됐나입니다. 잠그기 전에 거를 때 봅니다 — 기록하지 않습니다."""
        if self._events is None:
            return False
        last = self._relayed.get(str(note_id))
        return last is None or self._monotonic() - last >= self._lane.reconcile_poll_seconds

    async def take(
        self, note_id: Tsid, progress: LiveProgress, *, read_new: bool
    ) -> tuple[LiveProgress, Intake | None]:
        """Args:
            read_new: 새 전사를 읽을 때인가입니다. 끝난 회의나 새 것이 없는 회의면 거짓이고,
                그때는 스트림의 재처리만 봅니다.

        Returns:
            갱신된 진행 상태와 들 것. 들 것이 없으면 `None` 입니다.
        """
        if self._events is None:
            return progress, await self._from_source(note_id, progress) if read_new else None
        try:
            events = await self._events.read_batch(note_id)
        except Exception as error:  # noqa: BLE001 — 스트림이 죽어도 REST 경로는 돕니다
            self._warn_once("실시간 스트림을 읽지 못해 REST 로 읽습니다", error)
            return progress, await self._from_source(note_id, progress) if read_new else None
        self._warned = None
        sorted_ = _sort(events)
        if sorted_.ended is not None:
            if progress.boundary_sequence is None:
                progress = await self._repository.save_boundary(note_id, sorted_.ended)
            await self._events.acknowledge(note_id, sorted_.ended_ids)
        if sorted_.reprocess_requests:
            # 요청을 넣는 동안 처리 구간은 안 바뀝니다. 요청마다 다시 읽지 않습니다.
            processed = await self._repository.load_processed_ranges(note_id)
            for request in sorted_.reprocess_requests:
                start, end = request.reprocess_range
                # 다 넣었을 때만 ack 합니다. 못 넣었으면 요청이 pending 에 남아 다음 tick 이 다시 듭니다.
                if await self._republish(note_id, start, end, processed):
                    await self._events.acknowledge(note_id, (request.id,))
        # 회의 종료는 주기와 무관하게 relay 를 한 번 더 부르는 계기입니다.
        if sorted_.ended is not None or self._due(self._relayed, note_id):
            await self.relay_waiting(note_id)
        await self._acknowledge_stale(note_id, progress, sorted_.fresh_lines)
        if sorted_.reprocess_lines:
            reprocess = await self._uncovered(note_id, sorted_.reprocess_lines)
            if reprocess:
                return progress, _intake(progress, reprocess, reprocess=True)
        if not read_new:
            return progress, None
        fresh = tuple(e for e in sorted_.fresh_lines if _sequence(e) > progress.watermark_sequence)
        if (
            self._lane.consume_events
            and fresh
            and _sequence(fresh[0]) == progress.watermark_sequence + 1
        ):
            return progress, _intake(progress, fresh)
        if self._lane.consume_events and not self._reconcile_due(note_id):
            return progress, None
        return progress, await self._from_source(note_id, progress)

    async def relay_waiting(self, note_id: Tsid) -> None:
        """대기 칸의 구간 가운데 아직 처리 안 된 줄만 다시 넣고, 다음 확인 시각을 미룹니다.

        다 덮였으면 그 구간을 닫습니다. 넣은 줄이 스트림에서 사라져도 다음 확인 때 다시 넣으므로
        잃지 않습니다.
        """
        if self._events is None:
            return
        waiting = await self._repository.find_waiting(note_id, self._clock())
        if not waiting:
            return
        processed = await self._repository.load_processed_ranges(note_id)
        resolved: list[Tsid] = []
        republished: dict[Tsid, datetime] = {}
        for attempt in waiting:
            if all(
                is_covered(sequence, processed)
                for sequence in range(attempt.from_sequence, attempt.to_sequence + 1)
            ):
                resolved.append(attempt.run_key)
            elif await self._republish(
                note_id, attempt.from_sequence, attempt.to_sequence, processed
            ):
                republished[attempt.run_key] = self._clock() + timedelta(
                    seconds=reprocess_delay_seconds(
                        attempt.delivery_count,
                        self._lane.reprocess_backoff_seconds,
                        self._lane.reprocess_backoff_max_seconds,
                    )
                )
        if resolved or republished:
            await self._repository.record_relay(self._clock(), resolved, republished)

    async def _uncovered(
        self, note_id: Tsid, lines: tuple[LiveEvent, ...]
    ) -> tuple[LiveEvent, ...]:
        """다시 든 줄 가운데 이미 처리된 것은 ack 하고, 남은 것을 이어지는 만큼 돌려줍니다."""
        if self._events is None:
            return ()
        processed = await self._repository.load_processed_ranges(note_id)
        covered = tuple(e.id for e in lines if is_covered(_sequence(e), processed))
        await self._events.acknowledge(note_id, covered)
        return tuple(e for e in lines if not is_covered(_sequence(e), processed))

    async def _republish(
        self,
        note_id: Tsid,
        from_sequence: int,
        to_sequence: int,
        processed: tuple[tuple[int, int], ...],
    ) -> bool:
        if self._events is None:
            return False
        segments: list[CommittedSegment] = []
        after = from_sequence - 1
        try:
            # 한 페이지로 안 끝나는 긴 구간도 끝까지 읽습니다. 모자라게 넣고 넣었다고 하면 잃습니다.
            while after < to_sequence:
                page = await self._source.load_segments(note_id, after_sequence=after)
                if not page.segments:
                    break
                segments += [s for s in page.segments if s.sequence <= to_sequence]
                after = page.segments[-1].sequence
        except LiveRetryableError as error:
            self._warn_once("재처리 구간을 읽지 못해 다음 주기로 미룹니다", error)
            return False
        missing = [s for s in segments if not is_covered(s.sequence, processed)]
        if missing:
            await self._events.publish_reprocess(note_id, missing)
        return True

    async def _acknowledge_stale(
        self, note_id: Tsid, progress: LiveProgress, fresh: tuple[LiveEvent, ...]
    ) -> None:
        """이미 지난 전사입니다. 기록은 끝났는데 ack 전에 죽은 자리라 그냥 지나갑니다."""
        if self._events is None:
            return
        stale = tuple(e.id for e in fresh if _sequence(e) <= progress.watermark_sequence)
        await self._events.acknowledge(note_id, stale)

    def _warn_once(self, message: str, error: Exception) -> None:
        """같은 실패는 처음 한 번만 냅니다. 1 초 루프라 접지 않으면 경보가 로그에 묻힙니다."""
        error_type = type(error).__name__
        if self._warned == error_type:
            return
        self._warned = error_type
        logger.warning("%s: error_type=%s", message, error_type)

    def _reconcile_due(self, note_id: Tsid) -> bool:
        return self._due(self._reconciled, note_id)

    def _due(self, last_seen: dict[str, float], note_id: Tsid) -> bool:
        """정합성 주기가 지났으면 참이고 이번 시각을 적습니다. 첫 호출은 늘 참입니다."""
        now = self._monotonic()
        last = last_seen.get(str(note_id))
        if last is not None and now - last < self._lane.reconcile_poll_seconds:
            return False
        last_seen[str(note_id)] = now
        return True

    async def _from_source(self, note_id: Tsid, progress: LiveProgress) -> Intake:
        page = await self._source.load_segments(note_id, after_sequence=progress.watermark_sequence)
        return Intake(page)


def _sort(events: tuple[LiveEvent, ...]) -> _Sorted:
    ended = [e.boundary_sequence for e in events if e.kind is LiveEventKind.ENDED]
    lines = [e for e in events if e.kind is LiveEventKind.TRANSCRIPT]
    return _Sorted(
        ended[-1] if ended else None,
        tuple(e.id for e in events if e.kind is LiveEventKind.ENDED),
        tuple(e for e in events if e.kind is LiveEventKind.REPROCESS),
        tuple(sorted((e for e in lines if e.reprocess), key=_sequence)),
        tuple(sorted((e for e in lines if not e.reprocess), key=_sequence)),
    )


def _contiguous(lines: tuple[LiveEvent, ...]) -> tuple[LiveEvent, ...]:
    """앞에서부터 sequence 가 이어지는 만큼 듭니다. 같은 줄의 중복도 같이 돌려줍니다 — 그래야
    한 번 처리한 뒤 중복까지 ack 되어 다음 tick 에 다시 처리되지 않습니다."""
    taken: list[LiveEvent] = []
    for event in lines:
        if taken and _sequence(event) not in (_sequence(taken[-1]), _sequence(taken[-1]) + 1):
            break
        taken.append(event)
    return tuple(taken)


def _intake(
    progress: LiveProgress, lines: tuple[LiveEvent, ...], *, reprocess: bool = False
) -> Intake:
    contiguous = _contiguous(lines)
    by_sequence: dict[int, CommittedSegment] = {}
    for event in contiguous:
        if event.segment is not None:
            by_sequence.setdefault(event.segment.sequence, event.segment)
    return Intake(
        SegmentPage(
            progress.note_id,
            progress.boundary_sequence is not None,
            progress.boundary_sequence,
            tuple(by_sequence[sequence] for sequence in sorted(by_sequence)),
        ),
        tuple((e.id, _sequence(e)) for e in contiguous),
        reprocess,
    )


def _sequence(event: LiveEvent) -> int:
    return event.segment.sequence if event.segment is not None else -1
