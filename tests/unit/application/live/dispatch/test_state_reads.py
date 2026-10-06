"""할 일 없는 회의는 목록이 그대로면 진행 상태를 다시 읽지 않는가.

1초마다 도는 루프라, 녹음이 멈춘 회의마다 tick 마다 상태를 읽으면 그것만으로 DB 왕복이 쌓입니다.
"""

from dataclasses import replace
from datetime import datetime, timedelta

from tests.doubles.live_context import FakeLiveSource
from tests.unit.application.live.dispatch.data import NOTE, NOW, _Monotonic
from tests.unit.application.live.dispatch.fakes import _CountingStates, _Now, _service

from heymoa.application.dto.live.dispatch import LiveProgressDto, MeetingDiscoveryDto
from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.services.live_dispatch.live_dispatch_service import LiveDispatchService

IDLE = MeetingDiscoveryDto(NOTE, meeting_ended=False, max_sequence=1, boundary_sequence=None)
EMPTY = SegmentPageDto(NOTE, meeting_ended=False, boundary_sequence=None, segments=())


def _repository(next_waiting_at: datetime | None = None) -> _CountingStates:
    progress = LiveProgressDto(NOTE, 1, None, last_progress_at=NOW)
    return _CountingStates({NOTE: progress}, next_waiting_at=next_waiting_at)


def _dispatch(
    source: FakeLiveSource, repository: _CountingStates, clock: _Now | None = None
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
    repository = _repository()
    service = _dispatch(FakeLiveSource((IDLE,), {NOTE: EMPTY}), repository)

    await _ticks(service, 10)

    assert repository.state_reads == 1


async def test_전사_번호가_오르면_다시_읽습니다() -> None:
    source = FakeLiveSource((IDLE,), {NOTE: EMPTY})
    repository = _repository()
    service = _dispatch(source, repository)
    await _ticks(service, 3)

    source.discoveries = (replace(IDLE, max_sequence=2),)
    await _ticks(service, 1)

    assert repository.state_reads == 2


async def test_회의가_끝나면_다시_읽습니다() -> None:
    source = FakeLiveSource((IDLE,), {NOTE: EMPTY})
    repository = _repository()
    service = _dispatch(source, repository)
    await _ticks(service, 3)

    source.discoveries = (replace(IDLE, meeting_ended=True, boundary_sequence=1),)
    await _ticks(service, 1)

    assert repository.state_reads == 2


async def test_대기_칸이_다시_들_시각이_되면_다시_읽습니다() -> None:
    """목록은 그대로여도 실패한 구간이 시간이 되면 다시 듭니다."""
    clock = _Now()
    repository = _repository(next_waiting_at=NOW + timedelta(seconds=30))
    service = _dispatch(FakeLiveSource((IDLE,), {NOTE: EMPTY}), repository, clock)
    await _ticks(service, 3)

    clock.now = NOW + timedelta(seconds=30)
    await _ticks(service, 1)

    assert repository.state_reads == 2


async def test_프로세스가_다시_뜨면_처음부터_읽습니다() -> None:
    repository = _repository()
    source = FakeLiveSource((IDLE,), {NOTE: EMPTY})
    await _ticks(_dispatch(source, repository), 3)

    await _ticks(_dispatch(source, repository), 1)

    assert repository.state_reads == 2
