"""할 일 없는 회의는 목록이 그대로면 진행 상태를 다시 읽지 않는가.

1초마다 도는 루프라, 녹음이 멈춘 회의마다 tick 마다 상태를 읽으면 그것만으로 DB 왕복이 쌓입니다.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from tests.doubles.live_context import FakeLiveSource
from tests.doubles.live_progress.repository import FakeLiveProgresses
from tests.unit.application.live.dispatch.data import NOTE, NOW, _Monotonic
from tests.unit.application.live.dispatch.fakes import _service

from heymoa.application.dto.live.dispatch import (
    LiveNoteStateDto,
    LiveProgressDto,
    MeetingDiscoveryDto,
)
from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch.live_dispatch_service import LiveDispatchService

IDLE = MeetingDiscoveryDto(NOTE, meeting_ended=False, max_sequence=1, boundary_sequence=None)
EMPTY = SegmentPageDto(NOTE, meeting_ended=False, boundary_sequence=None, segments=())


class _Counting(FakeLiveProgresses):
    """진행 상태를 읽은 회의 수를 셉니다. 대기 칸이 다시 들 시각을 정해 둘 수 있습니다."""

    def __init__(self, next_waiting_at: datetime | None = None) -> None:
        super().__init__({NOTE: LiveProgressDto(NOTE, 1, None)})
        self.state_reads = 0
        self._fixed_waiting_at = next_waiting_at

    async def find_states_by_note_ids(
        self, note_ids: Sequence[Tsid]
    ) -> dict[Tsid, LiveNoteStateDto]:
        self.state_reads += len(note_ids)
        states = await super().find_states_by_note_ids(note_ids)
        return {
            note_id: replace(state, next_waiting_at=self._fixed_waiting_at)
            for note_id, state in states.items()
        }


class _Now:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _dispatch(
    source: FakeLiveSource, repository: _Counting, clock: _Now | None = None
) -> LiveDispatchService:
    return _service(
        source=source,
        repository=repository,
        clock=clock or _Now(),
        monotonic=_Monotonic(*range(10_000)),
    )


async def _ticks(service: LiveDispatchService, count: int) -> None:
    for _ in range(count):
        await service.tick()


async def test_목록이_그대로인_할_일_없는_회의는_처음_한_번만_읽습니다() -> None:
    repository = _Counting()
    service = _dispatch(FakeLiveSource((IDLE,), {NOTE: EMPTY}), repository)

    await _ticks(service, 10)

    assert repository.state_reads == 1


async def test_전사_번호가_오르면_다시_읽습니다() -> None:
    source = FakeLiveSource((IDLE,), {NOTE: EMPTY})
    repository = _Counting()
    service = _dispatch(source, repository)
    await _ticks(service, 3)

    source.discoveries = (replace(IDLE, max_sequence=2),)
    await _ticks(service, 1)

    assert repository.state_reads == 2


async def test_회의가_끝나면_다시_읽습니다() -> None:
    source = FakeLiveSource((IDLE,), {NOTE: EMPTY})
    repository = _Counting()
    service = _dispatch(source, repository)
    await _ticks(service, 3)

    source.discoveries = (replace(IDLE, meeting_ended=True, boundary_sequence=1),)
    await _ticks(service, 1)

    assert repository.state_reads == 2


async def test_대기_칸이_다시_들_시각이_되면_다시_읽습니다() -> None:
    """목록은 그대로여도 실패한 구간이 시간이 되면 다시 듭니다."""
    clock = _Now()
    repository = _Counting(next_waiting_at=NOW + timedelta(seconds=30))
    service = _dispatch(FakeLiveSource((IDLE,), {NOTE: EMPTY}), repository, clock)
    await _ticks(service, 3)

    clock.now = NOW + timedelta(seconds=30)
    await _ticks(service, 1)

    assert repository.state_reads == 2


async def test_프로세스가_다시_뜨면_처음부터_읽습니다() -> None:
    repository = _Counting()
    source = FakeLiveSource((IDLE,), {NOTE: EMPTY})
    await _ticks(_dispatch(source, repository), 3)

    await _ticks(_dispatch(source, repository), 1)

    assert repository.state_reads == 2
