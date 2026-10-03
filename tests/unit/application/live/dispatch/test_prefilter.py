"""할 일 없는 회의는 잠근 뒤처럼 상태를 다시 읽지 않고 건너뜁니다 (APP-741).

**1초마다 목록의 회의 전부를 잠갔다 풀었습니다.** 잠금 하나가 연결 하나와 왕복 여럿이라
끝난 회의가 쌓일수록 그만큼이 매초 부하였습니다. 잠그기 전에 한 번에 읽고 거릅니다.
"""

# ruff: noqa: F403, F405, I001
from datetime import timedelta

from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.application.dto.live.dispatch import AttemptDto, LiveNoteStateDto


class _Repository(FakeLiveProgresses):
    def __init__(
        self,
        progress: dict[Tsid, LiveProgressDto] | None = None,
        attempts: dict[Tsid, AttemptDto] | None = None,
    ) -> None:
        super().__init__(progress, attempts)
        self.loaded: list[Tsid] = []
        self.batches: list[tuple[Tsid, ...]] = []

    @property
    def claimed(self) -> list[str]:
        """거르기를 지나 잠근 뒤 상태를 다시 읽은 회의입니다."""
        return [str(note_id) for note_id in self.loaded]

    async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        self.loaded.append(note_id)
        return await super().find_state_by_note_id(note_id)

    async def find_states_by_note_ids(
        self, note_ids: Sequence[Tsid]
    ) -> dict[Tsid, LiveNoteStateDto]:
        self.batches.append(tuple(note_ids))
        return await super().find_states_by_note_ids(note_ids)


def _progress(
    watermark: int, boundary: int | None, lane: LaneStatus = LaneStatus.ACTIVE
) -> dict[Tsid, LiveProgressDto]:
    failure = None if lane is LaneStatus.ACTIVE else "차단"
    return {NOTE: LiveProgressDto(NOTE, watermark, boundary, lane, failure)}


async def test_끝까지_분석한_회의는_잠그지도_다시_읽지도_않습니다() -> None:
    repository = _Repository(_progress(1, 1))
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: SegmentPageDto(NOTE, True, 1, ())}
    )

    report = await _service(source=source, repository=repository).tick()

    assert (repository.claimed, repository.loaded, repository.batches) == ([], [], [(NOTE,)])
    assert report.notes[0].lock_missed is False


async def test_새_전사가_없는_녹음_중_회의는_잠그지_않습니다() -> None:
    repository = _Repository(_progress(1, None))
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, False, 1, None),), {NOTE: _page()})

    await _service(source=source, repository=repository).tick()

    assert (repository.claimed, repository.loaded, source.segment_calls) == ([], [], [])


async def test_새_전사가_오면_잠그고_처리합니다() -> None:
    repository = _Repository(_progress(0, None))

    await _service(repository=repository).tick()

    assert (repository.claimed, repository.loaded) == ([str(NOTE)], [NOTE])
    assert repository.progress[NOTE].watermark_sequence == 1


async def test_끝난_회의는_경계를_저장하러_잠급니다() -> None:
    repository = _Repository(_progress(1, None))
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: SegmentPageDto(NOTE, True, 1, ())}
    )

    await _service(source=source, repository=repository).tick()

    assert repository.claimed == [str(NOTE)]
    assert repository.progress[NOTE].boundary_sequence == 1


async def test_열린_시도는_새_전사가_없어도_잠그고_이어갑니다() -> None:
    repository = _Repository(attempts={NOTE: _attempt()})
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, False, 0, None),), {NOTE: _page()})
    runs = _ScriptedRuns(recoveries=[ApplyResultDto(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert repository.claimed == [str(NOTE)]
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]


async def test_막힌_lane_은_잠그지_않고_상태만_알립니다() -> None:
    repository = _Repository(_progress(0, None, LaneStatus.BLOCKED_AUTH))

    report = await _service(repository=repository).tick()

    assert (repository.claimed, repository.loaded) == ([], [])
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_AUTH


async def test_저장된_경계와_어긋난_목록은_끝난_회의여도_잠그고_lane_을_막습니다() -> None:
    """**거르기가 계약 위반을 삼키면 안 됩니다.** 전에는 잠근 뒤 검증해서 lane 을 막았습니다."""
    repository = _Repository(_progress(1, 1))
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, False, 1, None),), {NOTE: _page()})

    report = await _service(source=source, repository=repository).tick()

    assert repository.claimed == [str(NOTE)]
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_목록이_멈췄다고_알려_준_따라가는_회의는_잠그지_않습니다() -> None:
    """**멈춘 회의가 쌓여도 매초 잠금과 `/transcript` 가 늘지 않습니다.** 목록 한 번이 전부입니다."""
    repository = _Repository(_progress(1, None))
    stopped = MeetingDiscoveryDto(NOTE, False, 1, None)
    source = FakeLiveSource(
        (), {NOTE: SegmentPageDto(NOTE, False, None, ())}, followed={NOTE: stopped}
    )
    service = _service(source=source, repository=repository)

    await service.tick()
    await service.tick()

    assert (repository.claimed, source.segment_calls) == ([], [])


async def test_한꺼번에_못_읽으면_거르지_않고_회의마다_잠가서_봅니다() -> None:
    """**거르기가 격리를 무너뜨리면 안 됩니다.** 전에는 한 회의의 읽기 실패가 그 회의만 멈췄습니다."""

    class _Broken(_Repository):
        async def find_states_by_note_ids(
            self, note_ids: Sequence[Tsid]
        ) -> dict[Tsid, LiveNoteStateDto]:
            await asyncio.sleep(0)
            raise RuntimeError("attempt row 가 불변식을 어깁니다")

    repository = _Broken(_progress(0, None))

    report = await _service(repository=repository).tick()

    assert (repository.claimed, repository.loaded) == ([str(NOTE)], [NOTE])
    assert report.notes[0].error_type is None


async def test_대기_칸이_없는_끝난_회의는_잠그지_않습니다() -> None:
    """할 일 없는 회의를 잠그면 끝난 회의가 쌓일수록 그만큼이 부하입니다."""
    repository = _Repository(_progress(1, 1))
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: SegmentPageDto(NOTE, True, 1, ())}
    )

    await _service(source=source, repository=repository).tick()

    assert repository.claimed == []


async def test_목록의_회의_줄이_계약을_어기면_주기는_돌고_그_어긋남을_보고합니다() -> None:
    """종료 표시와 경계가 어긋난 줄은 서버가 계약을 어긴 것입니다. 그 줄을 믿지 않고 버릴 뿐,
    다른 회의까지 멈추지 않습니다. 버린 회의는 전사를 직접 물어 판정합니다."""
    repository = _Repository(_progress(0, None))
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, True, 1, None),), {NOTE: _page()})

    report = await _service(source=source, repository=repository).tick()

    assert (report.discovery_blocked, report.discovery_error_type) == (False, "LiveContractError")


async def test_목록과_밀린_진행에_같이_있는_회의는_한_번만_잠그고_처리합니다() -> None:
    repository = _Repository(_progress(0, None))

    report = await _service(repository=repository).tick()

    assert (repository.claimed, [note.note_id for note in report.notes]) == ([str(NOTE)], [NOTE])


async def test_끝난_회의라도_다시_들_대기_칸이_있으면_잠급니다() -> None:
    """**재처리는 거르지 않습니다.** 거르면 실패한 구간이 영영 다시 안 듭니다."""
    repository = _Repository(_progress(1, 1))
    repository.log.append(
        AttemptDto(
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
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: SegmentPageDto(NOTE, True, 1, ())}
    )

    await _service(source=source, repository=repository).tick()

    assert repository.claimed == [str(NOTE)]
