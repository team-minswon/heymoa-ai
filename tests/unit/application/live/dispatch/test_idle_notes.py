"""녹음이 멈춘 회의를 얼마나 자주 묻나.

**server discovery 는 녹음 세션이 살아 있거나 막 끝난 회의만 줍니다.** 목록에 없는데 원장에
밀려 있는 회의는 중지된 회의입니다 — 녹음이 다시 시작되거나 종료되면 목록에 다시 오릅니다.
"""

from tests.doubles.live_context import FakeLiveSource
from tests.doubles.live_progress.repository import FakeLiveProgressRepository
from tests.unit.application.live.dispatch.data import NOTE, NOW, SEGMENT, _Clock
from tests.unit.application.live.dispatch.fakes import _service

from heymoa.application.dto.live.dispatch import LiveProgress, MeetingDiscovery
from heymoa.application.dto.live.segments import CommittedSegment, SegmentPage
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.services.live_dispatch.service import LiveDispatchService

EMPTY = SegmentPage(NOTE, meeting_ended=False, boundary_sequence=None, segments=())


def _stopped(watermark: int = 1) -> FakeLiveProgressRepository:
    return FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, watermark, None)})


def _dispatch(
    source: FakeLiveSource, repository: FakeLiveProgressRepository
) -> LiveDispatchService:
    return _service(source=source, repository=repository, clock=_Clock(*[NOW] * 100))


async def _ticks(service: LiveDispatchService, count: int) -> None:
    for _ in range(count):
        await service.tick()


async def test_목록에_없는_회의는_빈_답_뒤에_전사를_거의_안_묻습니다() -> None:
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, _stopped())

    await _ticks(service, 20)

    assert len(source.segment_calls) == 1


async def test_목록에_없어도_읽을_전사가_남았으면_매_tick_묻습니다() -> None:
    """녹음을 멈춘 직후 시간 마감을 기다리는 꼬리가 여기 걸립니다."""
    tail = SegmentPage(NOTE, False, None, (CommittedSegment(SEGMENT, 2, "가", NOW),))
    source = FakeLiveSource((), {NOTE: tail})
    service = _dispatch(source, _stopped())

    await _ticks(service, 5)

    assert len(source.segment_calls) == 5


async def test_녹음이_다시_시작되면_다음_tick_에_묻습니다() -> None:
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, _stopped())
    await _ticks(service, 3)

    source.discoveries = (MeetingDiscovery(NOTE, False, 2, None),)
    await _ticks(service, 1)

    assert source.segment_calls == [(NOTE, 1), (NOTE, 1)]


async def test_회의가_끝나면_다음_tick_에_경계를_저장합니다() -> None:
    repository = _stopped()
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, repository)
    await _ticks(service, 3)

    source.discoveries = (MeetingDiscovery(NOTE, True, 1, 1),)
    source.pages[NOTE] = SegmentPage(NOTE, True, 1, ())
    await _ticks(service, 1)

    assert repository.progress[NOTE].boundary_sequence == 1


async def test_목록을_못_읽은_tick_은_건너뛰지_않습니다() -> None:
    """**목록이 비어 보이는 것이지 회의가 멈춘 것이 아닙니다.** 녹음 중인 회의를 재우면
    server 가 돌아온 뒤에도 그 회의가 늦게 깹니다."""

    class _Down(FakeLiveSource):
        async def discover_meetings(self) -> tuple[MeetingDiscovery, ...]:
            raise LiveRetryableError("discovery 503")

    source = _Down((), {NOTE: EMPTY})
    service = _dispatch(source, _stopped())

    await _ticks(service, 4)

    assert len(source.segment_calls) == 4


async def test_목록에_있어도_새_전사가_없으면_묻지_않습니다() -> None:
    """말이 없는 녹음 중 회의입니다. 물어도 빈 답이고, 새 전사는 discovery 가 먼저 압니다."""
    source = FakeLiveSource((MeetingDiscovery(NOTE, False, 1, None),), {NOTE: EMPTY})
    service = _dispatch(source, _stopped(watermark=1))

    await _ticks(service, 3)
    assert source.segment_calls == []

    source.discoveries = (MeetingDiscovery(NOTE, False, 2, None),)
    await _ticks(service, 1)
    assert source.segment_calls == [(NOTE, 1)]
