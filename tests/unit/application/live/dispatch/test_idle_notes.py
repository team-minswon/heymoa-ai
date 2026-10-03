"""녹음이 멈춘 회의와 ai 가 모르는 사이 끝난 회의를 목록 한 번으로 가립니다.

**server discovery 는 녹음 세션이 살아 있거나 막 끝난 회의만 줍니다.** 원장에 경계 없이 남은
회의는 `noteId` 로 따라가겠다고 알려, 목록 밖이어도 상태와 마지막 전사 번호를 같이 받습니다
(APP-710). 회의마다 `/transcript` 를 묻는 것은 목록이 답하지 못한 회의뿐입니다.
"""

from datetime import datetime, timedelta

from tests.doubles.live_context import FakeLiveSource
from tests.doubles.live_progress.repository import FakeLiveProgresses
from tests.factories.policies import LANE
from tests.unit.application.live.dispatch.data import NOTE, NOW, SEGMENT, _Clock, _Monotonic
from tests.unit.application.live.dispatch.fakes import _service

from heymoa.application.dto.live.dispatch import LiveProgressDto, MeetingDiscoveryDto
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.services.live_dispatch.live_dispatch_service import LiveDispatchService
from heymoa.domain.value_objects.live_dispatch import LaneStatus

EMPTY = SegmentPageDto(NOTE, meeting_ended=False, boundary_sequence=None, segments=())
STOPPED = MeetingDiscoveryDto(NOTE, meeting_ended=False, max_sequence=1, boundary_sequence=None)
ENDED = MeetingDiscoveryDto(NOTE, meeting_ended=True, max_sequence=1, boundary_sequence=1)


def _stopped(watermark: int = 1) -> FakeLiveProgresses:
    return FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, watermark, None)})


def _dispatch(source: FakeLiveSource, repository: FakeLiveProgresses) -> LiveDispatchService:
    return _service(
        source=source,
        repository=repository,
        clock=_Clock(*[NOW] * 100),
        monotonic=_Monotonic(*range(10_000)),
    )


async def _ticks(service: LiveDispatchService, count: int) -> None:
    for _ in range(count):
        await service.tick()


async def test_녹음을_멈춘_회의는_목록이_상태를_실어_와서_회의별로_묻지_않습니다() -> None:
    source = FakeLiveSource((), {NOTE: EMPTY}, followed={NOTE: STOPPED})
    service = _dispatch(source, _stopped())

    await _ticks(service, 600)

    assert source.segment_calls == []
    assert source.discover_calls[-1] == (NOTE,)


async def test_말_없는_녹음은_목록의_번호가_watermark_를_안_넘으면_묻지_않습니다() -> None:
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, False, 1, None),), {NOTE: EMPTY})
    service = _dispatch(source, _stopped(watermark=1))

    await _ticks(service, 3)
    assert source.segment_calls == []

    source.discoveries = (MeetingDiscoveryDto(NOTE, False, 2, None),)
    await _ticks(service, 1)
    assert source.segment_calls == [(NOTE, 1)]


async def test_멈춘_뒤_늦게_확정된_꼬리는_다음_tick_에_읽습니다() -> None:
    """**녹음을 멈춘 뒤에 마지막 전사가 확정될 수 있습니다.** 번호가 오른 것을 목록이 알려 줍니다."""
    source = FakeLiveSource((), {NOTE: EMPTY}, followed={NOTE: STOPPED})
    service = _dispatch(source, _stopped())
    await _ticks(service, 5)

    source.followed[NOTE] = MeetingDiscoveryDto(NOTE, False, 2, None)
    source.pages[NOTE] = SegmentPageDto(
        NOTE, False, None, (CommittedSegmentDto(SEGMENT, 2, "가", NOW),)
    )
    await _ticks(service, 1)

    assert source.segment_calls == [(NOTE, 1)]


async def test_목록_창보다_오래_내려가_있던_사이에_끝난_회의도_경계를_저장합니다() -> None:
    """ai 가 30분 넘게 내려가 있으면 그 회의는 server 의 최근 종료 창 밖입니다. 새로 뜬 ai 가
    원장의 회의를 따라가겠다고 알려서 종료를 받습니다."""
    repository = _stopped()
    source = FakeLiveSource((), {NOTE: SegmentPageDto(NOTE, True, 1, ())}, followed={NOTE: ENDED})
    service = _dispatch(source, repository)

    await _ticks(service, 1)

    assert repository.progress[NOTE].boundary_sequence == 1


async def test_경계까지_처리한_회의는_더_따라가지_않습니다() -> None:
    repository = _stopped()
    source = FakeLiveSource((), {NOTE: SegmentPageDto(NOTE, True, 1, ())}, followed={NOTE: ENDED})
    service = _dispatch(source, repository)
    await _ticks(service, 1)

    await _ticks(service, 1)

    assert source.discover_calls == [(NOTE,), ()]
    assert source.segment_calls == [(NOTE, 1)]


async def test_경계_저장이_실패하면_다음_tick_에_다시_저장합니다() -> None:
    class _FailsOnce(FakeLiveProgresses):
        failed = False

        async def update_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgressDto:
            if not self.failed:
                self.failed = True
                raise RuntimeError("db down")
            return await super().update_boundary(note_id, boundary_sequence)

    repository = _FailsOnce({NOTE: LiveProgressDto(NOTE, 1, None)})
    source = FakeLiveSource((), {NOTE: SegmentPageDto(NOTE, True, 1, ())}, followed={NOTE: ENDED})
    service = _dispatch(source, repository)

    await _ticks(service, 1)
    assert repository.progress[NOTE].boundary_sequence is None

    await _ticks(service, 1)
    assert repository.progress[NOTE].boundary_sequence == 1
    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


async def test_옛_server_가_답하지_않은_회의를_끝났다고도_막혔다고도_보지_않습니다() -> None:
    """**새 ai 가 먼저 나가면 이 조합입니다.** 목록에 없다는 것은 아무 판정도 아닙니다 —
    경계는 정본 `/transcript` 가 끝났다고 할 때만 저장합니다."""
    repository = _stopped()
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, repository)

    await _ticks(service, 3)

    assert repository.progress[NOTE] == LiveProgressDto(NOTE, 1, None)
    assert source.discover_calls == [(NOTE,)] * 3


async def test_옛_server_가_따라가기를_모르면_회의별로_묻습니다() -> None:
    """**server 를 되돌리면 이 조합이 됩니다.** 목록이 답하지 않은 회의는 예전처럼 매 tick
    `/transcript` 로 가립니다. 종료를 놓치지 않는 것이 호출 수보다 먼저입니다."""
    repository = _stopped()
    source = FakeLiveSource((), {NOTE: EMPTY})
    service = _dispatch(source, repository)

    await _ticks(service, 3)
    source.pages[NOTE] = SegmentPageDto(NOTE, True, 1, ())
    await _ticks(service, 1)

    assert len(source.segment_calls) == 4
    assert repository.progress[NOTE].boundary_sequence == 1


async def test_목록을_못_읽은_tick_은_회의별로_묻습니다() -> None:
    """**목록이 비어 보이는 것이지 회의가 멈춘 것이 아닙니다.**"""

    class _Down(FakeLiveSource):
        async def discover_meetings(
            self, following: tuple[Tsid, ...] = ()
        ) -> tuple[MeetingDiscoveryDto, ...]:
            raise LiveRetryableError("discovery 503")

    source = _Down((), {NOTE: EMPTY})
    service = _dispatch(source, _stopped())

    await _ticks(service, 4)

    assert len(source.segment_calls) == 4


async def test_따라가는_회의가_server_상한을_넘으면_나눠_묻고_회의별로는_묻지_않습니다() -> None:
    """**상한에서 자르면 잘린 회의가 매 tick 회의별 조회로 남습니다.** 최근 것부터 나눕니다."""
    notes = sorted((new_tsid() for _ in range(201)), key=str)
    repository = FakeLiveProgresses({note: LiveProgressDto(note, 0, None) for note in notes})
    source = FakeLiveSource(
        (),
        {note: SegmentPageDto(note, False, None, ()) for note in notes},
        followed={note: MeetingDiscoveryDto(note, False, 0, None) for note in notes},
    )
    service = _dispatch(source, repository)

    await _ticks(service, 1)

    assert source.discover_calls == [tuple(notes[1:]), (notes[0],)]
    assert source.segment_calls == []


async def test_경계를_저장한_뒤에_온_낡은_목록은_막지_않고_전사로_확인합니다() -> None:
    """**목록은 잠금 밖에서 읽은 힌트입니다.** 그 사이 다른 인스턴스가 종료 경계를 저장했으면
    목록이 「안 끝남」이라 해도 계약 위반이 아닙니다. 정본인 `/transcript` 로 확인합니다."""
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 2, 2)})
    source = FakeLiveSource((STOPPED,), {NOTE: SegmentPageDto(NOTE, True, 2, ())})
    service = _dispatch(source, repository)

    await _ticks(service, 1)

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE
    assert source.segment_calls == [(NOTE, 2)]


async def test_경계를_저장한_뒤_전사도_안_끝났다고_하면_막습니다() -> None:
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, 1)})
    regressed = SegmentPageDto(NOTE, False, None, (CommittedSegmentDto(SEGMENT, 2, "가", NOW),))
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, False, 2, None),), {NOTE: regressed})
    service = _dispatch(source, repository)

    await _ticks(service, 1)

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_나눠_묻다_실패해도_먼저_받은_목록은_씁니다() -> None:
    notes = sorted((new_tsid() for _ in range(201)), key=str)
    repository = FakeLiveProgresses({note: LiveProgressDto(note, 0, None) for note in notes})

    class _FailsSecond(FakeLiveSource):
        async def discover_meetings(
            self, following: tuple[Tsid, ...] = ()
        ) -> tuple[MeetingDiscoveryDto, ...]:
            if self.discover_calls:
                self.discover_calls.append(following)
                raise LiveRetryableError("discovery 503")
            return await super().discover_meetings(following)

    source = _FailsSecond(
        (),
        {note: SegmentPageDto(note, False, None, ()) for note in notes},
        followed={note: MeetingDiscoveryDto(note, False, 0, None) for note in notes},
    )
    service = _dispatch(source, repository)

    await _ticks(service, 1)

    assert source.segment_calls == [(notes[0], 0)]


async def test_첫_목록이_답한_회의는_다시_묻지_않습니다() -> None:
    notes = sorted((new_tsid() for _ in range(201)), key=str)
    repository = FakeLiveProgresses({note: LiveProgressDto(note, 0, None) for note in notes})
    source = FakeLiveSource(
        (MeetingDiscoveryDto(notes[0], False, 0, None),),
        {note: SegmentPageDto(note, False, None, ()) for note in notes},
        followed={note: MeetingDiscoveryDto(note, False, 0, None) for note in notes},
    )
    service = _dispatch(source, repository)

    await _ticks(service, 1)

    assert source.discover_calls == [tuple(notes[1:])]


class _Now:
    def __init__(self) -> None:
        self.value = NOW

    def __call__(self) -> datetime:
        return self.value


def _waiting_tail() -> tuple[FakeLiveSource, LiveDispatchService, _Now]:
    """녹음 중인 회의에 배치를 못 채운 꼬리 하나가 있습니다."""
    tail = SegmentPageDto(NOTE, False, None, (CommittedSegmentDto(SEGMENT, 2, "가", NOW),))
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, False, 2, None),), {NOTE: tail})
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

    source.discoveries = (MeetingDiscoveryDto(NOTE, False, 3, None),)
    await _ticks(service, 1)

    assert source.segment_calls == [(NOTE, 1), (NOTE, 1)]
