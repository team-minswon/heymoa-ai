"""무엇을 들고, 대기 칸을 어떻게 다시 드는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from datetime import timedelta

import anyio

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.domain.value_objects.live_dispatch import DeliveryPhase


async def test_서버가_run_을_처리_중이라고_하면_새_시도를_만들지_않고_기다립니다() -> None:
    """새 run 으로 같은 구간을 들면 서버의 옛 run 이 끝날 때 두 번 반영됩니다."""
    repository = FakeLiveProgresses(attempts={NOTE: _attempt()})
    runs = _ScriptedRuns(recoveries=[ApplyResultDto(ApplyStatus.IN_PROGRESS)])
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})

    report = await _service(runs=runs, repository=repository, source=source).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.STARTED,
        "IN_PROGRESS",
    )
    assert repository.find(RUN) == _attempt()
    assert source.segment_calls == []


async def test_재처리_단계의_시도는_보고에_그_단계가_실립니다() -> None:
    repository = FakeLiveProgresses()
    for key in (RUN, RUN_2, parse_tsid("0K9GVJT2C4Q2F")):
        repository.log.append(AttemptDto(key, NOTE, 1, 1).as_failed("TimeoutError"))
    repository.progress[NOTE] = LiveProgressDto(NOTE, 0, None)
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")])

    report = await _service(
        runs=runs, repository=repository, run_keys=_RunKeys(parse_tsid("0K9GVJT2C4Q2G"))
    ).tick()

    assert report.notes[0].delivery is DeliveryPhase.REPROCESS


async def test_새_대기_칸이_덮는_옛_대기_칸은_닫힙니다() -> None:
    old = AttemptDto(RUN, NOTE, 1, 1, delivery_count=3).as_failed(
        "TimeoutError", next_attempt_at=NOW
    )
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, 1)})
    repository.log.append(old)
    newer = AttemptDto(RUN_2, NOTE, 1, 2, delivery_count=4)
    repository.progress[NOTE] = LiveProgressDto(NOTE, 1, 2)
    await repository.save_started_attempt(newer)

    await repository.update_attempt_failed(
        newer.as_failed("TimeoutError", next_attempt_at=NOW + timedelta(minutes=4)),
        advance_watermark=True,
    )

    assert repository.find(RUN).next_attempt_at is None  # type: ignore[union-attr]


def _segment(sequence: int) -> CommittedSegmentDto:
    return CommittedSegmentDto(SEGMENT, sequence, FULL_LINE, NOW)


def _short(sequence: int) -> CommittedSegmentDto:
    """게이트를 혼자 못 채우는 지난 줄입니다. 여러 줄이 한 배치로 섭니다."""
    return CommittedSegmentDto(SEGMENT, sequence, "짧은 줄", NOW - timedelta(hours=1))


def _waiting(
    run_key: Tsid = RUN, from_sequence: int = 1, to_sequence: int = 1, *, due: bool = True
) -> AttemptDto:
    """배달 상한을 넘겨 대기 칸으로 간 구간입니다."""
    offset = timedelta(seconds=-1 if due else 30)
    return AttemptDto(
        run_key, NOTE, from_sequence, to_sequence, delivery_count=LANE.delivery_limit
    ).as_failed("TimeoutError", next_attempt_at=NOW + offset)


def _ended(watermark: int = 1) -> FakeLiveSource:
    """끝난 회의입니다. 새 전사가 없어 대기 칸이 아니면 잠글 일이 없습니다."""
    return FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, watermark, watermark),),
        {NOTE: SegmentPageDto(NOTE, True, watermark, (_segment(1),))},
    )


def _ended_repository(*log: AttemptDto, watermark: int = 1) -> FakeLiveProgresses:
    """대기 칸의 구간마다 그 앞의 배달을 채웁니다. 배달 횟수는 로그의 줄 수로 셉니다."""
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, watermark, watermark)}, now=NOW)
    for attempt in log:
        if attempt.next_attempt_at is not None:
            repository.log.extend(
                AttemptDto(new_tsid(), NOTE, attempt.from_sequence, attempt.to_sequence).as_failed(
                    "TimeoutError"
                )
                for _ in range(attempt.delivery_count - 1)
            )
        repository.log.append(attempt)
    return repository


def _applied() -> _ScriptedRuns:
    return _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )


async def test_다시_들_때가_된_대기_구간은_끝난_회의에서도_REST_로_읽어_처리합니다() -> None:
    """워터마크 규칙 없이 듭니다. 회의가 끝난 뒤에 들어오는 재처리입니다."""
    repository = _ended_repository(_waiting())
    runs = _applied()

    report = await _service(
        source=_ended(), repository=repository, runs=runs, run_keys=_RunKeys(RUN_2)
    ).tick()

    assert (report.notes[0].attempt_status, report.notes[0].delivery) == (
        AttemptStatus.PROCESSED,
        DeliveryPhase.REPROCESS,
    )


async def test_재처리한_구간은_처리_구간에_들고_워터마크는_그대로입니다() -> None:
    repository = _ended_repository(_waiting())

    await _service(
        source=_ended(), repository=repository, runs=_applied(), run_keys=_RunKeys(RUN_2)
    ).tick()

    assert (await repository.find_processed_ranges_by_note_id(NOTE), repository.progress[NOTE]) == (
        ((1, 1),),
        LiveProgressDto(NOTE, 1, 1),
    )


async def test_재처리는_구간_앞자리부터_읽습니다() -> None:
    source = _ended()

    await _service(
        source=source,
        repository=_ended_repository(_waiting()),
        runs=_applied(),
        run_keys=_RunKeys(RUN_2),
    ).tick()

    assert source.segment_calls == [(NOTE, 0)]


async def test_드는_구간은_다음_확인_시각을_미룹니다() -> None:
    """이번 재처리가 또 실패해도 그 시각에 다시 봅니다. 미루지 않으면 매 tick 모델을 부릅니다."""
    repository = _ended_repository(_waiting())

    await _service(
        source=_ended(), repository=repository, runs=_applied(), run_keys=_RunKeys(RUN_2)
    ).tick()

    assert repository.find(RUN).next_attempt_at > NOW  # type: ignore[union-attr,operator]


async def test_아직_시각이_안_된_대기_구간은_읽지_않습니다() -> None:
    source = _ended()

    await _service(source=source, repository=_ended_repository(_waiting(due=False))).tick()

    assert source.segment_calls == []


async def test_뒤의_처리가_대기_구간을_다_덮으면_읽지_않고_닫습니다() -> None:
    source = _ended()
    repository = _ended_repository(_waiting(), AttemptDto(RUN_2, NOTE, 1, 1).as_processed())

    await _service(source=source, repository=repository).tick()

    assert (source.segment_calls, repository.find(RUN).next_attempt_at) == ([], None)  # type: ignore[union-attr]


async def test_대기_구간이_여럿이어도_tick_하나에_하나만_들고_표시는_한_번에_남깁니다() -> None:
    """구간마다 트랜잭션을 열면 한 tick 의 DB 왕복이 실패 구간 수만큼 늘어납니다."""
    third = parse_tsid("0K9GVJT2C4Q2F")
    repository = _ended_repository(
        _waiting(RUN, 1, 1),
        _waiting(third, 1, 1),
        AttemptDto(RUN_2, NOTE, 5, 5).as_processed(),
        _waiting(parse_tsid("0K9GVJT2C4Q2G"), 5, 5),
        watermark=5,
    )
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True, max_sequence=5)],
        applies=[ApplyResultDto(ApplyStatus.APPLIED)],
    )

    await _service(source=_ended(5), repository=repository, runs=runs).tick()

    assert (repository.relays, set(repository.relayed)) == (1, {RUN})


async def test_긴_재처리_구간은_페이지를_넘겨_끝까지_읽습니다() -> None:
    """모자라게 들고 들었다고 하면 뒤쪽 줄을 잃습니다."""

    class _Paged(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
            self.segment_calls.append((note_id, after_sequence))
            nxt = after_sequence + 1
            return SegmentPageDto(NOTE, True, 3, (_short(nxt),) if nxt <= 3 else ())

    source = _Paged((MeetingDiscoveryDto(NOTE, True, 3, 3),))
    runs = _ScriptedRuns(
        snapshots=[_snapshot(1, 3, ended=True)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )

    report = await _service(
        source=source,
        repository=_ended_repository(_waiting(RUN, 1, 3), watermark=3),
        runs=runs,
        run_keys=_RunKeys(RUN_2),
    ).tick()

    assert (report.notes[0].from_sequence, report.notes[0].to_sequence) == (1, 3)


async def test_일부가_이미_처리된_구간은_앞에서부터_이어지는_남은_줄만_듭니다() -> None:
    """한 sequence 는 PROCESSED 시도 하나에만 듭니다. 가운데가 덮였으면 앞쪽만 들고 뒤쪽은 다음 확인 때 듭니다."""

    class _Paged(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
            return SegmentPageDto(
                NOTE, True, 3, tuple(_short(s) for s in range(after_sequence + 1, 4))
            )

    runs = _applied()
    repository = _ended_repository(
        _waiting(RUN, 1, 3), AttemptDto(RUN_2, NOTE, 2, 2).as_processed(), watermark=3
    )

    report = await _service(
        source=_Paged((MeetingDiscoveryDto(NOTE, True, 3, 3),)),
        repository=repository,
        runs=runs,
        run_keys=_RunKeys(parse_tsid("0K9GVJT2C4Q2F")),
    ).tick()

    assert (report.notes[0].from_sequence, report.notes[0].to_sequence) == (1, 1)


async def test_재처리_구간을_못_읽으면_확인_시각을_미루지_않습니다() -> None:
    """다음 tick 이 다시 읽습니다. 미루면 읽지도 않은 구간이 backoff 만큼 늦습니다."""

    class _Down(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
            raise LiveRetryableError("503")

    repository = _ended_repository(_waiting())

    await _service(
        source=_Down((MeetingDiscoveryDto(NOTE, True, 1, 1),)), repository=repository
    ).tick()

    assert repository.find(RUN).next_attempt_at <= NOW  # type: ignore[union-attr,operator]


async def test_재처리가_또_실패하면_새_대기_칸이_옛_칸을_덮습니다() -> None:
    """같은 구간이 두 줄로 다시 들지 않습니다."""
    repository = _ended_repository(_waiting())
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")])

    await _service(
        source=_ended(), repository=repository, runs=runs, run_keys=_RunKeys(RUN_2)
    ).tick()

    assert [
        a.run_key for a in await repository.find_waiting_attempts(NOTE, NOW + timedelta(days=1))
    ] == [RUN_2]


async def test_회의_종료를_처음_본_tick_에_대기_칸을_지금으로_당깁니다() -> None:
    """회의 뒤 분석의 준비 판정은 30 초만 기다립니다. backoff 를 다 기다리면 분석이 먼저 끝납니다."""
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, None)}, now=NOW)
    repository.log.append(
        AttemptDto(RUN, NOTE, 1, 1, delivery_count=LANE.delivery_limit).as_failed(
            "TimeoutError", next_attempt_at=NOW + timedelta(minutes=30)
        )
    )
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: SegmentPageDto(NOTE, True, 1, ())}
    )

    await _service(source=source, repository=repository).tick()

    assert repository.find(RUN).next_attempt_at == NOW  # type: ignore[union-attr]


async def test_스냅숏이_회의_종료를_먼저_알려도_대기_칸을_당깁니다() -> None:
    """전사는 안 끝났다고 읽었는데 스냅숏을 묻는 사이 회의가 끝난 자리입니다."""
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, None)}, now=NOW)
    repository.log.append(
        AttemptDto(RUN, NOTE, 1, 1, delivery_count=LANE.delivery_limit).as_failed(
            "TimeoutError", next_attempt_at=NOW + timedelta(minutes=30)
        )
    )
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, False, 2, None),),
        {NOTE: SegmentPageDto(NOTE, False, None, (_segment(2),))},
    )
    runs = _ScriptedRuns(
        snapshots=[_snapshot(2, 2, ended=True)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )

    await _service(source=source, repository=repository, runs=runs, run_keys=_RunKeys(RUN_2)).tick()

    assert repository.find(RUN).next_attempt_at == NOW  # type: ignore[union-attr]


async def test_대기_칸을_못_당겨도_회의_종료_경계는_섭니다() -> None:
    """당기기는 앞당기는 것뿐입니다. 실패로 경계 저장이나 배치를 망치면 잃는 쪽이 더 큽니다."""

    class _Stuck(FakeLiveProgresses):
        async def update_waiting_attempts_due(
            self, note_id: Tsid, at: datetime, span: tuple[int, int] | None = None
        ) -> tuple[AttemptDto, ...]:
            raise ConnectionError("db")

    repository = _Stuck({NOTE: LiveProgressDto(NOTE, 1, None)}, now=NOW)
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: SegmentPageDto(NOTE, True, 1, ())}
    )

    await _service(source=source, repository=repository).tick()

    assert repository.progress[NOTE].boundary_sequence == 1


class _CountingWaiting(FakeLiveProgresses):
    def __init__(self) -> None:
        super().__init__()
        self.waiting_calls = 0

    async def find_waiting_attempts(self, note_id: Tsid, now: datetime) -> tuple[AttemptDto, ...]:
        self.waiting_calls += 1
        return await super().find_waiting_attempts(note_id, now)


async def test_다시_들_대기_칸이_없으면_대기_칸을_조회하지_않습니다() -> None:
    """잠근 뒤 읽은 상태가 이미 `waiting_due` 를 알려 줍니다. 매 cycle 한 번씩 헛조회였습니다."""
    repository = _CountingWaiting()

    await _service(repository=repository).tick()

    assert repository.waiting_calls == 0


async def test_다시_들_대기_칸이_있으면_대기_칸을_조회합니다() -> None:
    repository = _CountingWaiting()
    repository.log.append(
        AttemptDto(RUN, NOTE, 1, 1).as_failed("TimeoutError", next_attempt_at=NOW)
    )
    repository.progress[NOTE] = LiveProgressDto(NOTE, 1, None)

    await _service(repository=repository, run_keys=_RunKeys(RUN_2)).tick()

    assert repository.waiting_calls == 1


async def test_앞으로_가지_않는_페이지를_받으면_재처리_읽기를_멈춥니다() -> None:
    """서버가 `after` 를 어기고 같은 줄을 되돌려 주면 읽기가 끝나지 않고 tick 이 멈춥니다."""

    class _Stuck(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
            self.segment_calls.append((note_id, after_sequence))
            return SegmentPageDto(NOTE, True, 3, (_short(1),))

    source = _Stuck((MeetingDiscoveryDto(NOTE, True, 3, 3),))

    with anyio.fail_after(5):
        await _service(
            source=source,
            runs=_applied(),
            repository=_ended_repository(_waiting(RUN, 1, 3), watermark=3),
            run_keys=_RunKeys(RUN_2),
        ).tick()

    assert len(source.segment_calls) == 2
