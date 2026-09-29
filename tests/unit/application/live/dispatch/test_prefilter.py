"""할 일 없는 회의는 잠그지 않고 건너뜁니다 (APP-741).

**1초마다 목록의 회의 전부를 잠갔다 풀었습니다.** 잠금 하나가 연결 하나와 왕복 여럿이라
끝난 회의가 쌓일수록 그만큼이 매초 부하였습니다. 잠그기 전에 한 번에 읽고 거릅니다.
"""

# ruff: noqa: F403, F405, I001
from collections.abc import AsyncGenerator
from datetime import timedelta
from contextlib import asynccontextmanager

from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.application.dto.live.dispatch import Attempt, LiveNoteState
from heymoa.application.services.live_dispatch.service import LiveDispatchService
from heymoa.application.dto.live.segments import CommittedSegment
from tests.doubles.live_events import FakeLiveEvents


class _Lock(Running):
    def __init__(self) -> None:
        super().__init__()
        self.claimed: list[str] = []

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        self.claimed.append(key)
        async with super().claim(key) as claimed:
            yield claimed


class _Repository(FakeLiveProgressRepository):
    def __init__(
        self,
        progress: dict[Tsid, LiveProgress] | None = None,
        attempts: dict[Tsid, Attempt] | None = None,
    ) -> None:
        super().__init__(progress, attempts)
        self.loaded: list[Tsid] = []
        self.batches: list[tuple[Tsid, ...]] = []

    async def load_state(self, note_id: Tsid) -> LiveNoteState:
        self.loaded.append(note_id)
        return await super().load_state(note_id)

    async def load_states(self, note_ids: Sequence[Tsid]) -> dict[Tsid, LiveNoteState]:
        self.batches.append(tuple(note_ids))
        return await super().load_states(note_ids)


def _progress(
    watermark: int, boundary: int | None, lane: LaneStatus = LaneStatus.ACTIVE
) -> dict[Tsid, LiveProgress]:
    failure = None if lane is LaneStatus.ACTIVE else "차단"
    return {NOTE: LiveProgress(NOTE, watermark, boundary, lane, failure)}


async def test_끝까지_분석한_회의는_잠그지도_다시_읽지도_않습니다() -> None:
    repository = _Repository(_progress(1, 1))
    lock = _Lock()
    source = FakeLiveSource(
        (MeetingDiscovery(NOTE, True, 1, 1),), {NOTE: SegmentPage(NOTE, True, 1, ())}
    )

    report = await _service(source=source, repository=repository, running=lock).tick()

    assert (lock.claimed, repository.loaded, repository.batches) == ([], [], [(NOTE,)])
    assert report.notes[0].lock_missed is False


async def test_새_전사가_없는_녹음_중_회의는_잠그지_않습니다() -> None:
    repository = _Repository(_progress(1, None))
    lock = _Lock()
    source = FakeLiveSource((MeetingDiscovery(NOTE, False, 1, None),), {NOTE: _page()})

    await _service(source=source, repository=repository, running=lock).tick()

    assert (lock.claimed, repository.loaded, source.segment_calls) == ([], [], [])


async def test_새_전사가_오면_잠그고_처리합니다() -> None:
    repository = _Repository(_progress(0, None))
    lock = _Lock()

    await _service(repository=repository, running=lock).tick()

    assert (lock.claimed, repository.loaded) == ([str(NOTE)], [NOTE])
    assert repository.progress[NOTE].watermark_sequence == 1


async def test_끝난_회의는_경계를_저장하러_잠급니다() -> None:
    repository = _Repository(_progress(1, None))
    lock = _Lock()
    source = FakeLiveSource(
        (MeetingDiscovery(NOTE, True, 1, 1),), {NOTE: SegmentPage(NOTE, True, 1, ())}
    )

    await _service(source=source, repository=repository, running=lock).tick()

    assert lock.claimed == [str(NOTE)]
    assert repository.progress[NOTE].boundary_sequence == 1


async def test_열린_시도는_새_전사가_없어도_잠그고_이어갑니다() -> None:
    repository = _Repository(attempts={NOTE: _attempt()})
    lock = _Lock()
    source = FakeLiveSource((MeetingDiscovery(NOTE, False, 0, None),), {NOTE: _page()})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository, running=lock).tick()

    assert lock.claimed == [str(NOTE)]
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]


async def test_막힌_lane_은_잠그지_않고_상태만_알립니다() -> None:
    repository = _Repository(_progress(0, None, LaneStatus.BLOCKED_AUTH))
    lock = _Lock()

    report = await _service(repository=repository, running=lock).tick()

    assert (lock.claimed, repository.loaded) == ([], [])
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_AUTH


async def test_저장된_경계와_어긋난_목록은_끝난_회의여도_잠그고_lane_을_막습니다() -> None:
    """**거르기가 계약 위반을 삼키면 안 됩니다.** 전에는 잠근 뒤 검증해서 lane 을 막았습니다."""
    repository = _Repository(_progress(1, 1))
    lock = _Lock()
    source = FakeLiveSource((MeetingDiscovery(NOTE, False, 1, None),), {NOTE: _page()})

    report = await _service(source=source, repository=repository, running=lock).tick()

    assert lock.claimed == [str(NOTE)]
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_목록이_멈췄다고_알려_준_따라가는_회의는_잠그지_않습니다() -> None:
    """**멈춘 회의가 쌓여도 매초 잠금과 `/transcript` 가 늘지 않습니다.** 목록 한 번이 전부입니다."""
    repository = _Repository(_progress(1, None))
    lock = _Lock()
    stopped = MeetingDiscovery(NOTE, False, 1, None)
    source = FakeLiveSource(
        (), {NOTE: SegmentPage(NOTE, False, None, ())}, followed={NOTE: stopped}
    )
    service = _service(source=source, repository=repository, running=lock)

    await service.tick()
    await service.tick()

    assert (lock.claimed, source.segment_calls) == ([], [])


async def test_한꺼번에_못_읽으면_거르지_않고_회의마다_잠가서_봅니다() -> None:
    """**거르기가 격리를 무너뜨리면 안 됩니다.** 전에는 한 회의의 읽기 실패가 그 회의만 멈췄습니다."""

    class _Broken(_Repository):
        async def load_states(self, note_ids: Sequence[Tsid]) -> dict[Tsid, LiveNoteState]:
            await asyncio.sleep(0)
            raise RuntimeError("attempt row 가 불변식을 어깁니다")

    repository = _Broken(_progress(0, None))
    lock = _Lock()

    report = await _service(repository=repository, running=lock).tick()

    assert (lock.claimed, repository.loaded) == ([str(NOTE)], [NOTE])
    assert report.notes[0].error_type is None


def _ended_service(repository: "_Repository", lock: "_Lock") -> LiveDispatchService:
    """끝난 회의 하나를 스트림과 함께 보는 서비스입니다. 재발행 주기는 첫 tick 에 늘 됐습니다."""
    source = FakeLiveSource(
        (MeetingDiscovery(NOTE, True, 1, 1),), {NOTE: SegmentPage(NOTE, True, 1, ())}
    )
    service = _service(source=source, repository=repository, running=lock)
    events = FakeLiveEvents()
    service._deps = replace(service._deps, events=events)  # noqa: SLF001
    service._intake._events = events  # noqa: SLF001
    return service


async def test_끝난_회의라도_다시_들_대기_칸이_있으면_잠급니다() -> None:
    """**재처리는 거르지 않습니다.** 거르면 실패한 구간이 영영 다시 안 듭니다."""
    repository = _Repository(_progress(1, 1))
    repository.log.append(
        Attempt(
            RUN_2,
            NOTE,
            1,
            1,
            AttemptStatus.FAILED,
            delivery_count=3,
            failure="LiveRetryableError",
            next_attempt_at=repository.now - timedelta(seconds=1),
        )
    )
    lock = _Lock()

    await _ended_service(repository, lock).tick()

    assert lock.claimed == [str(NOTE)]


async def test_대기_칸이_없는_끝난_회의는_재발행_주기여도_잠그지_않습니다() -> None:
    """할 일 없는 회의를 재발행 주기마다 잠그면 끝난 회의가 쌓일수록 그만큼이 부하입니다."""
    repository = _Repository(_progress(1, 1))
    lock = _Lock()

    await _ended_service(repository, lock).tick()

    assert lock.claimed == []


async def test_스트림에_사건이_남은_회의는_새_전사가_없어도_잠급니다() -> None:
    events = FakeLiveEvents()
    events.add_transcript(NOTE, CommittedSegment(SEGMENT, 1, "다시 든 줄", NOW), reprocess=True)
    repository = _Repository(_progress(1, 1))
    lock = _Lock()
    source = FakeLiveSource(
        (MeetingDiscovery(NOTE, True, 1, 1),), {NOTE: SegmentPage(NOTE, True, 1, ())}
    )
    service = _service(source=source, repository=repository, running=lock)
    service._deps = replace(service._deps, events=events)  # noqa: SLF001
    service._intake._events = events  # noqa: SLF001
    service._intake._relayed[str(NOTE)] = service._monotonic()  # noqa: SLF001

    await service.tick()

    assert lock.claimed == [str(NOTE)]


async def test_목록이_계약을_어기면_주기를_멈추고_아무_회의도_잠그지_않습니다() -> None:
    """종료 표시와 경계가 어긋난 목록은 서버가 계약을 어긴 것입니다. 추측으로 이어 가지 않습니다."""
    repository = _Repository(_progress(0, None))
    lock = _Lock()
    source = FakeLiveSource((MeetingDiscovery(NOTE, True, 1, None),), {NOTE: _page()})

    report = await _service(source=source, repository=repository, running=lock).tick()

    assert (report.discovery_blocked, report.notes, lock.claimed) == (True, (), [])


async def test_목록과_밀린_진행에_같이_있는_회의는_한_번만_잠그고_처리합니다() -> None:
    repository = _Repository(_progress(0, None))
    lock = _Lock()

    report = await _service(repository=repository, running=lock).tick()

    assert (lock.claimed, [note.note_id for note in report.notes]) == ([str(NOTE)], [NOTE])
