"""서버가 끝을 알리지 않은 채 전사가 멈춘 회의를 멈춘 lane 으로 내리고, 다시 말하면 되살리는가.

server 는 따라가겠다고 알린 회의가 남아 있는 한 목록에 계속 싣습니다(APP-710). 끝이 오지 않은 회의는
그대로 두면 1 초 폴링의 밀린 회의와 목록 요청에 영영 남습니다.
"""

from dataclasses import replace
from datetime import datetime, timedelta

from tests.doubles.live_context import FakeLiveSource
from tests.doubles.live_progress.repository import FakeLiveProgresses
from tests.factories.policies import LANE
from tests.unit.application.live.dispatch.data import NOTE, NOW, SEGMENT, _Monotonic
from tests.unit.application.live.dispatch.fakes import _CountingStates, _Now, _service

from heymoa.application.dto.live.dispatch import LiveProgressDto, MeetingDiscoveryDto
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.services.live_dispatch.live_dispatch_service import LiveDispatchService
from heymoa.domain.value_objects.live_dispatch import LaneStatus

WINDOW = timedelta(seconds=LANE.idle_lane_stop_seconds)
QUIET = MeetingDiscoveryDto(NOTE, meeting_ended=False, max_sequence=1, boundary_sequence=None)
EMPTY = SegmentPageDto(NOTE, meeting_ended=False, boundary_sequence=None, segments=())


class _DiscoveryDown(FakeLiveSource):
    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscoveryDto, ...]:
        raise LiveRetryableError("목록 장애")


def _progress(
    *, last_progress_at: datetime = NOW, lane: LaneStatus = LaneStatus.ACTIVE
) -> LiveProgressDto:
    failure = None if lane is LaneStatus.ACTIVE else "idle"
    return LiveProgressDto(NOTE, 1, None, lane, failure, last_progress_at)


def _dispatch(
    source: FakeLiveSource, repository: FakeLiveProgresses, clock: _Now
) -> LiveDispatchService:
    return _service(
        source=source, repository=repository, clock=clock, monotonic=_Monotonic(*range(10_000))
    )


async def test_전사가_창_넘게_멈춘_회의는_멈춘_lane_으로_내린다() -> None:
    clock, repository = _Now(), FakeLiveProgresses({NOTE: _progress()})
    service = _dispatch(FakeLiveSource((QUIET,), {NOTE: EMPTY}), repository, clock)
    clock.now = NOW + WINDOW

    await service.tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.STOPPED_IDLE


async def test_창_안의_조용한_회의는_내리지_않는다() -> None:
    clock, repository = _Now(), FakeLiveProgresses({NOTE: _progress()})
    service = _dispatch(FakeLiveSource((QUIET,), {NOTE: EMPTY}), repository, clock)
    clock.now = NOW + WINDOW - timedelta(seconds=1)

    await service.tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


async def test_상태를_다시_안_읽는_동안에도_창이_지나면_내린다() -> None:
    """할 일 없는 회의의 상태 읽기 생략이 멈춤 판정을 가리지 않습니다."""
    clock, repository = _Now(), _CountingStates({NOTE: _progress()})
    service = _dispatch(FakeLiveSource((QUIET,), {NOTE: EMPTY}), repository, clock)
    await service.tick()
    await service.tick()
    clock.now = NOW + WINDOW

    await service.tick()

    assert (repository.state_reads, repository.progress[NOTE].lane_status) == (
        2,
        LaneStatus.STOPPED_IDLE,
    )


async def test_대기_칸이_남은_회의는_내리지_않는다() -> None:
    """실패한 구간을 다시 들 회의입니다. 내리면 그 구간을 잃습니다."""
    clock = _Now()
    repository = _CountingStates({NOTE: _progress()}, next_waiting_at=NOW + WINDOW * 2)
    service = _dispatch(FakeLiveSource((QUIET,), {NOTE: EMPTY}), repository, clock)
    clock.now = NOW + WINDOW

    await service.tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


async def test_멈춘_회의가_다시_말하면_되살려_새_전사를_읽는다() -> None:
    clock = _Now()
    repository = FakeLiveProgresses({NOTE: _progress(lane=LaneStatus.STOPPED_IDLE)})
    page = SegmentPageDto(NOTE, False, None, (CommittedSegmentDto(SEGMENT, 2, "가", NOW),))
    source = FakeLiveSource((replace(QUIET, max_sequence=2),), {NOTE: page})
    service = _dispatch(source, repository, clock)

    await service.tick()

    assert (repository.progress[NOTE].lane_status, source.segment_calls) == (
        LaneStatus.ACTIVE,
        [(NOTE, 1)],
    )


async def test_멈춘_회의에_끝이_오면_되살린다() -> None:
    """안 되살리면 종료 경계를 못 받아 회의 뒤 분석이 준비를 기다리다 실패합니다."""
    clock = _Now()
    repository = FakeLiveProgresses({NOTE: _progress(lane=LaneStatus.STOPPED_IDLE)})
    ended = replace(QUIET, meeting_ended=True, boundary_sequence=1)
    page = replace(EMPTY, meeting_ended=True, boundary_sequence=1)

    await _dispatch(FakeLiveSource((ended,), {NOTE: page}), repository, clock).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


async def test_멈춘_회의는_목록이_그대로면_되살리지_않는다() -> None:
    clock = _Now()
    repository = FakeLiveProgresses({NOTE: _progress(lane=LaneStatus.STOPPED_IDLE)})
    source = FakeLiveSource((QUIET,), {NOTE: EMPTY})

    await _dispatch(source, repository, clock).tick()

    assert (repository.progress[NOTE].lane_status, source.segment_calls) == (
        LaneStatus.STOPPED_IDLE,
        [],
    )


async def test_목록을_못_읽은_tick_에는_내리지_않는다() -> None:
    """목록 장애로 상태를 모르는 회의를 멈춘 것으로 보지 않습니다."""
    clock, repository = _Now(), FakeLiveProgresses({NOTE: _progress()})
    service = _dispatch(_DiscoveryDown((QUIET,), {NOTE: EMPTY}), repository, clock)
    clock.now = NOW + WINDOW

    await service.tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


async def test_낡은_상태로는_다른_인스턴스가_진행한_회의를_내리지_않는다() -> None:
    """읽은 뒤 다른 인스턴스가 워터마크를 올렸으면 그 회의는 멈춘 것이 아닙니다."""
    clock = _Now()
    advanced = replace(_progress(), watermark_sequence=2)
    repository = _CountingStates({NOTE: advanced}, stale_watermark=1)
    service = _dispatch(FakeLiveSource((QUIET,), {NOTE: EMPTY}), repository, clock)
    clock.now = NOW + WINDOW

    await service.tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE
