"""녹음이 멈춘 회의를 얼마나 자주 묻나.

**server discovery 는 녹음 세션이 살아 있거나 막 끝난 회의만 줍니다.** 목록에 없는데 원장에
밀려 있는 회의는 중지된 회의입니다 — 녹음이 다시 시작되거나 종료되면 목록에 다시 오릅니다.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from tests.doubles.live_context import FakeLiveSource
from tests.doubles.live_progress.repository import FakeLiveProgressRepository
from tests.doubles.ports import Running
from tests.factories.policies import LANE
from tests.unit.application.live.dispatch.data import NOTE, NOW, SEGMENT, _Clock, _Monotonic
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
    return _service(
        source=source,
        repository=repository,
        clock=_Clock(*[NOW] * 100),
        monotonic=_Monotonic(*range(10_000)),
    )


async def _ticks(service: LiveDispatchService, count: int) -> None:
    for _ in range(count):
        await service.tick()


async def test_목록에_없는_회의는_빈_답이_이어질수록_덜_묻다가_상한에서_멈춥니다() -> None:
    """1·3·7… tick 을 건너뛰다 `max_unlisted_skips`(5분)에서 멈춥니다. 10분이면 아홉 번입니다."""
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, _stopped())

    await _ticks(service, 600)

    assert len(source.segment_calls) == 9


async def test_빈_답_뒤에_늦게_확정된_꼬리도_곧_읽습니다() -> None:
    """**녹음을 멈춘 뒤에 마지막 전사가 확정될 수 있습니다.** 첫 빈 답에 5분을 재우면
    그 꼬리가 5분 늦게 분석됩니다."""
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, _stopped())
    await _ticks(service, 1)

    source.pages[NOTE] = SegmentPage(NOTE, False, None, (CommittedSegment(SEGMENT, 2, "가", NOW),))
    await _ticks(service, 2)

    assert len(source.segment_calls) == 2


async def test_잠금을_놓친_tick_도_건너뛴_것으로_셉니다() -> None:
    """**인스턴스가 둘이면 잠금을 번갈아 잡습니다.** 잡은 tick 만 세면 쉬는 시간이 두 배가
    되고, 목록 창을 놓친 종료가 그만큼 늦게 섭니다."""

    class _Lock(Running):
        def __init__(self) -> None:
            super().__init__()
            self.taken = False

        @asynccontextmanager
        async def claim(self, key: str) -> AsyncGenerator[bool]:
            yield not self.taken

    lock = _Lock()
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _service(
        source=source,
        repository=_stopped(),
        running=lock,
        clock=_Clock(*[NOW] * 10),
        monotonic=_Monotonic(*range(10_000)),
    )
    await _ticks(service, 1)

    lock.taken = True
    await _ticks(service, 1)
    lock.taken = False
    await _ticks(service, 1)

    assert len(source.segment_calls) == 2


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
    await _ticks(service, 4)
    resting = len(source.segment_calls)

    source.discoveries = (MeetingDiscovery(NOTE, False, 2, None),)
    await _ticks(service, 1)

    assert len(source.segment_calls) == resting + 1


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


class _Now:
    def __init__(self) -> None:
        self.value = NOW

    def __call__(self) -> datetime:
        return self.value


def _waiting_tail() -> tuple[FakeLiveSource, LiveDispatchService, _Now]:
    """녹음 중인 회의에 배치를 못 채운 꼬리 하나가 있습니다."""
    tail = SegmentPage(NOTE, False, None, (CommittedSegment(SEGMENT, 2, "가", NOW),))
    source = FakeLiveSource((MeetingDiscovery(NOTE, False, 2, None),), {NOTE: tail})
    clock = _Now()
    service = _service(
        source=source,
        repository=_stopped(watermark=1),
        clock=clock,
        monotonic=_Monotonic(*range(10_000)),
    )
    return source, service, clock


async def test_배치가_안_찬_꼬리는_새_전사가_없으면_다시_읽지_않습니다() -> None:
    source, service, _ = _waiting_tail()

    await _ticks(service, 3)

    assert source.segment_calls == [(NOTE, 1)]


async def test_배치가_안_찬_꼬리도_시간_조건이_차면_다시_읽습니다() -> None:
    source, service, clock = _waiting_tail()
    await _ticks(service, 2)

    clock.value = NOW + timedelta(seconds=LANE.gate.time_threshold_seconds)
    await _ticks(service, 1)

    assert source.segment_calls == [(NOTE, 1), (NOTE, 1)]


async def test_배치가_안_찬_꼬리에_새_전사가_오면_다시_읽습니다() -> None:
    source, service, _ = _waiting_tail()
    await _ticks(service, 2)

    source.discoveries = (MeetingDiscovery(NOTE, False, 3, None),)
    await _ticks(service, 1)

    assert source.segment_calls == [(NOTE, 1), (NOTE, 1)]
