"""이번 tick 이 한 노트에서 무엇을 들 것인가입니다 — 대기 칸의 구간인가, 워터마크 다음인가.

대기 칸에서 다시 들 때가 된 구간이 있으면 그것이 먼저입니다. 그 구간의 전사를 REST 로 다시
읽어, 아직 처리 안 된 줄만 듭니다. 없으면 워터마크 다음부터 읽습니다.

**한 sequence 는 PROCESSED 시도 하나에만 듭니다**(`is_covered`). 대기 칸의 구간이 뒤의
처리로 다 덮였으면 읽지 않고 닫습니다.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from heymoa.application.dto.live.dispatch import AttemptDto, LiveProgressDto
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.domain.value_objects.live_dispatch import (
    is_covered,
    is_range_covered,
    reprocess_delay_seconds,
)

__all__ = ["Intake", "NoteIntakeService"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Intake:
    """이번 tick 에 들 전사입니다."""

    page: SegmentPageDto
    reprocess: bool = False
    """대기 칸에서 다시 든 구간입니다. 워터마크 규칙을 안 받습니다."""


class NoteIntakeService:
    def __init__(
        self,
        source: LiveSource,
        repository: LiveProgressRepository,
        lane: LiveLanePolicy,
        clock: Callable[[], datetime],
    ) -> None:
        self._source = source
        self._repository = repository
        self._lane = lane
        self._clock = clock
        self._warned: str | None = None

    async def take(
        self, note_id: Tsid, progress: LiveProgressDto, *, read_new: bool, waiting_due: bool
    ) -> Intake | None:
        """Args:
            read_new: 새 전사를 읽을 때인가입니다. 끝난 회의나 새 것이 없는 회의면 거짓이고,
                그때는 대기 칸만 봅니다.
            waiting_due: 다시 들 때가 된 대기 칸이 있나입니다(`LiveNoteState.waiting_due`).
                거짓이면 대기 칸을 조회하지 않습니다.

        Returns:
            들 것. 들 것이 없으면 `None` 입니다.
        """
        waiting = await self._take_waiting(note_id, progress) if waiting_due else None
        if waiting is not None or not read_new:
            return waiting
        page = await self._source.load_segments(note_id, after_sequence=progress.watermark_sequence)
        return Intake(page)

    async def _take_waiting(self, note_id: Tsid, progress: LiveProgressDto) -> Intake | None:
        """다시 들 때가 된 대기 구간 가운데 처리 안 된 것 하나를 듭니다.

        다 덮인 구간은 닫고, 드는 구간은 다음 확인 시각을 미룹니다 — 이번 재처리가 또 실패해도
        그 시각에 다시 보고, 매 tick 같은 구간으로 모델을 부르지 않습니다. 둘 다 한 트랜잭션입니다.
        tick 하나에 한 구간만 듭니다. 남은 구간은 여전히 때가 지나 있어 다음 tick 이 듭니다.
        게이트가 이 구간을 잘라 뒤쪽이 남으면 그 뒤쪽은 다음 확인 시각에 듭니다.
        """
        now = self._clock()
        waiting = await self._repository.find_waiting_attempts(note_id, now)
        if not waiting:
            return None
        processed = await self._repository.find_processed_ranges_by_note_id(note_id)
        resolved = [
            attempt.run_key
            for attempt in waiting
            if is_range_covered(attempt.from_sequence, attempt.to_sequence, processed)
        ]
        pending = [attempt for attempt in waiting if attempt.run_key not in resolved]
        relayed: dict[Tsid, datetime] = {}
        missing: tuple[CommittedSegmentDto, ...] = ()
        if pending:
            attempt = pending[0]
            loaded = await self._load_missing(note_id, attempt, processed)
            if loaded is not None:
                missing = loaded
                relayed[attempt.run_key] = now + timedelta(seconds=self._delay(attempt))
        if resolved or relayed:
            await self._repository.update_relayed_attempts(now, resolved, relayed)
        if not missing:
            return None
        return Intake(
            SegmentPageDto(
                note_id, progress.boundary_sequence is not None, progress.boundary_sequence, missing
            ),
            reprocess=True,
        )

    async def _load_missing(
        self, note_id: Tsid, attempt: AttemptDto, processed: tuple[tuple[int, int], ...]
    ) -> tuple[CommittedSegmentDto, ...] | None:
        """구간의 처리 안 된 줄을 앞에서부터 이어지는 만큼 돌려줍니다. 못 읽었으면 `None` 입니다.

        가운데가 덮였으면 앞쪽만 듭니다. 뒤쪽은 다음 확인 때 같은 방식으로 듭니다.
        """
        segments: list[CommittedSegmentDto] = []
        after = attempt.from_sequence - 1
        try:
            # 한 페이지로 안 끝나는 긴 구간도 끝까지 읽습니다. 모자라게 들고 들었다고 하면 잃습니다.
            while after < attempt.to_sequence:
                page = await self._source.load_segments(note_id, after_sequence=after)
                # 앞으로 가지 않는 페이지면 멈춥니다. 같은 줄을 되돌려 주는 서버에 매달리지 않습니다.
                if not page.segments or page.segments[-1].sequence <= after:
                    break
                segments += [s for s in page.segments if s.sequence <= attempt.to_sequence]
                after = page.segments[-1].sequence
        except LiveRetryableError as error:
            self._warn_once("재처리 구간을 읽지 못해 다음 tick 으로 미룹니다", error)
            return None
        self._warned = None
        return _contiguous(tuple(s for s in segments if not is_covered(s.sequence, processed)))

    def _delay(self, attempt: AttemptDto) -> float:
        return reprocess_delay_seconds(
            attempt.delivery_count,
            self._lane.reprocess_backoff_seconds,
            self._lane.reprocess_backoff_max_seconds,
        )

    def _warn_once(self, message: str, error: Exception) -> None:
        """같은 실패는 처음 한 번만 냅니다. 1 초 루프라 접지 않으면 경보가 로그에 묻힙니다."""
        error_type = type(error).__name__
        if self._warned == error_type:
            return
        self._warned = error_type
        logger.warning("%s: error_type=%s", message, error_type)


def _contiguous(segments: tuple[CommittedSegmentDto, ...]) -> tuple[CommittedSegmentDto, ...]:
    """앞에서부터 sequence 가 이어지는 만큼입니다. 배치는 이어진 구간이어야 합니다."""
    taken: list[CommittedSegmentDto] = []
    for segment in segments:
        if taken and segment.sequence != taken[-1].sequence + 1:
            break
        taken.append(segment)
    return tuple(taken)
