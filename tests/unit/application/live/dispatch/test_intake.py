"""사건 스트림에서 무엇을 들고, 언제 REST 로 물러서고, 대기 칸을 어떻게 다시 넣는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from datetime import timedelta

from tests.doubles.live_events import FakeLiveEvents

EVENTS_ON = LANE.model_copy(update={"consume_events": True})


def _segment(sequence: int) -> CommittedSegment:
    return CommittedSegment(SEGMENT, sequence, "가" * 150, NOW)


def _stream_service(
    events: FakeLiveEvents,
    *,
    lane: object = EVENTS_ON,
    repository: FakeLiveProgressRepository | None = None,
    runs: _ScriptedRuns | None = None,
    source: FakeLiveSource | None = None,
    run_keys: _RunKeys | None = None,
) -> LiveDispatchService:
    service = _service(
        source=source or FakeLiveSource((_discovery(),), {NOTE: _page()}),
        runs=runs,
        repository=repository,
        run_keys=run_keys,
        lane=lane,  # type: ignore[arg-type]
    )
    service._deps = replace(service._deps, events=events)  # noqa: SLF001
    service._intake._events = events  # noqa: SLF001
    return service


async def test_서버가_발행한_전사가_이어지면_REST_없이_그것을_들고_처리_뒤_ack_합니다() -> None:
    events = FakeLiveEvents()
    event_id = events.add_transcript(NOTE, _segment(1))
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    repository = FakeLiveProgressRepository()

    report = await _stream_service(events, source=source, repository=repository).tick()

    assert source.segment_calls == []
    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED
    assert repository.progress[NOTE].watermark_sequence == 1
    assert events.pending(NOTE) == ()
    assert event_id not in events.pending(NOTE)


async def test_전사가_워터마크에_이어지지_않으면_REST_로_물러섭니다() -> None:
    """발행이 유실된 자리입니다. 정합성 폴링이 REST 로 빈 자리를 채웁니다."""
    events = FakeLiveEvents()
    events.add_transcript(NOTE, _segment(3))
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})

    report = await _stream_service(events, source=source).tick()

    assert source.segment_calls == [(NOTE, 0)]
    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_스위치가_꺼져_있으면_서버_전사_사건은_안_들고_REST_로_읽습니다() -> None:
    """지나간 사건은 다음 tick 이 워터마크로 알아보고 ack 합니다."""
    events = FakeLiveEvents()
    events.add_transcript(NOTE, _segment(1))
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    service = _stream_service(events, lane=LANE, source=source)

    await service.tick()
    pending_after_first = events.pending(NOTE)
    await service.tick()

    assert source.segment_calls[0] == (NOTE, 0)
    assert (len(pending_after_first), events.pending(NOTE)) == (1, ())


async def test_이미_지난_전사_사건은_처리_없이_ack_합니다() -> None:
    events = FakeLiveEvents()
    events.add_transcript(NOTE, _segment(1))
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    source = FakeLiveSource((MeetingDiscovery(NOTE, True, 1, 1),), {NOTE: _page()})

    await _stream_service(events, source=source, repository=repository).tick()

    assert events.pending(NOTE) == ()
    assert source.segment_calls == []


async def test_종료_사건은_경계를_저장합니다() -> None:
    events = FakeLiveEvents()
    events.add_ended(NOTE, 1)
    events.add_transcript(NOTE, _segment(1))
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )

    await _stream_service(events, repository=repository, runs=runs).tick()

    assert repository.progress[NOTE] == LiveProgress(NOTE, 1, 1)


async def test_실패한_배치의_사건은_ack_하지_않아_다음_tick_이_다시_듭니다() -> None:
    events = FakeLiveEvents()
    events.add_transcript(NOTE, _segment(1))
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")])

    await _stream_service(events, runs=runs).tick()

    assert len(events.pending(NOTE)) == 1


async def test_상한을_넘겨_대기_칸으로_옮긴_배치의_사건은_ack_합니다() -> None:
    events = FakeLiveEvents()
    events.add_transcript(NOTE, _segment(1))
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")] * LANE.delivery_limit)
    keys = [RUN, RUN_2, parse_tsid("0K9GVJT2C4Q2F")]
    service = _stream_service(events, repository=repository, runs=runs, run_keys=_RunKeys(*keys))

    for _ in range(LANE.delivery_limit):
        await service.tick()

    assert events.pending(NOTE) == ()
    assert repository.progress[NOTE].watermark_sequence == 1


async def test_다시_들_시각이_지난_대기_구간을_전사_줄_단위로_다시_넣고_표시합니다() -> None:
    events = FakeLiveEvents()
    waiting = Attempt(RUN, NOTE, 1, 1, delivery_count=3).as_failed(
        "TimeoutError", next_attempt_at=NOW - timedelta(seconds=1)
    )
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    repository.log.append(waiting)
    source = FakeLiveSource((), {NOTE: _page()})

    report = await _stream_service(events, source=source, repository=repository).tick()

    assert events.published == [(NOTE, _page().segments)]
    assert RUN in repository.republished
    assert source.segment_calls == [(NOTE, 0)]
    assert report.notes[0].note_id == NOTE


async def test_대기_구간이_여럿이어도_표시는_한_번에_남깁니다() -> None:
    """구간마다 트랜잭션을 열면 relay 한 번의 DB 왕복이 실패 구간 수만큼 늘어납니다."""
    events = FakeLiveEvents()
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    for run_key in (RUN, RUN_2):
        repository.log.append(
            Attempt(run_key, NOTE, 1, 1, delivery_count=3).as_failed(
                "TimeoutError", next_attempt_at=NOW - timedelta(seconds=1)
            )
        )
    source = FakeLiveSource((), {NOTE: _page()})

    await _stream_service(events, source=source, repository=repository).tick()

    assert (repository.relays, set(repository.republished)) == (1, {RUN, RUN_2})


async def test_다시_넣은_전사는_끝난_회의에서도_워터마크_규칙_없이_처리되고_ack_됩니다() -> None:
    events = FakeLiveEvents()
    await events.publish_reprocess(NOTE, (_segment(1),))
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )
    source = FakeLiveSource((), {NOTE: _page()})

    report = await _stream_service(
        events, source=source, repository=repository, runs=runs, run_keys=_RunKeys(RUN_2)
    ).tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED
    assert repository.find(RUN_2).delivery_count == 1  # type: ignore[union-attr]
    assert repository.progress[NOTE] == LiveProgress(NOTE, 1, 1)
    assert events.pending(NOTE) == ()


async def test_아직_시각이_안_된_대기_구간은_다시_넣지_않습니다() -> None:
    events = FakeLiveEvents()
    waiting = Attempt(RUN, NOTE, 1, 1, delivery_count=3).as_failed(
        "TimeoutError", next_attempt_at=NOW + timedelta(seconds=30)
    )
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    repository.log.append(waiting)

    await _stream_service(
        events, source=FakeLiveSource((), {NOTE: _page()}), repository=repository
    ).tick()

    assert events.published == []


async def test_서버의_재처리_요청_사건도_같은_relay_로_다시_넣고_ack_합니다() -> None:
    events = FakeLiveEvents()
    events.add_reprocess(NOTE, 1, 1)
    events.mark_pending(NOTE)
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    source = FakeLiveSource((), {NOTE: _page()})

    await _stream_service(events, source=source, repository=repository).tick()

    assert events.published == [(NOTE, _page().segments)]
    assert [event.reprocess for event in await events.read_batch(NOTE)] == [True]


async def test_스위치가_켜지면_정합성_주기_안에서는_REST_를_안_부릅니다() -> None:
    events = FakeLiveEvents()
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    service = _stream_service(events, source=source)

    await service.tick()
    await service.tick()

    assert source.segment_calls == [(NOTE, 0)]


async def test_서버가_run_을_처리_중이라고_하면_새_시도를_만들지_않고_기다립니다() -> None:
    """새 run 으로 같은 구간을 들면 서버의 옛 run 이 끝날 때 두 번 반영됩니다."""
    repository = FakeLiveProgressRepository(attempts={NOTE: _attempt()})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)])
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})

    report = await _service(runs=runs, repository=repository, source=source).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.STARTED,
        "IN_PROGRESS",
    )
    assert repository.find(RUN) == _attempt()
    assert source.segment_calls == []


async def test_이미_처리된_줄의_재처리_사건은_처리_없이_ack_합니다() -> None:
    events = FakeLiveEvents()
    await events.publish_reprocess(NOTE, (_segment(1),))
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    repository.log.append(Attempt(RUN, NOTE, 1, 1).as_processed())
    runs = _ScriptedRuns()

    report = await _stream_service(
        events, source=FakeLiveSource((), {NOTE: _page()}), repository=repository, runs=runs
    ).tick()

    assert runs.snapshot_calls == []
    assert events.pending(NOTE) == ()
    assert report.notes[0].attempt_status is None


async def test_같은_줄이_두_번_다시_들어와도_한_번만_처리하고_둘_다_ack_합니다() -> None:
    events = FakeLiveEvents()
    await events.publish_reprocess(NOTE, (_segment(1),))
    await events.publish_reprocess(NOTE, (_segment(1),))
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResult(ApplyStatus.APPLIED)]
    )
    service = _stream_service(
        events,
        source=FakeLiveSource((), {NOTE: _page()}),
        repository=repository,
        runs=runs,
        run_keys=_RunKeys(RUN_2),
    )

    await service.tick()
    await service.tick()

    assert len(runs.apply_calls) == 1
    assert events.pending(NOTE) == ()


async def test_다시_넣은_줄이_스트림에서_사라져도_확인_시각에_다시_넣습니다() -> None:
    """넣었다는 표시로 닫지 않습니다. 뒤의 처리가 덮을 때만 닫습니다."""
    events = FakeLiveEvents()
    waiting = Attempt(RUN, NOTE, 1, 1, delivery_count=3).as_failed(
        "TimeoutError", next_attempt_at=NOW - timedelta(seconds=1)
    )
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)}, now=NOW)
    repository.log.append(waiting)
    source = FakeLiveSource((), {NOTE: _page()})
    first = _stream_service(events, source=source, repository=repository)
    await first.tick()
    lost = FakeLiveEvents()
    repository.log[0] = replace(repository.log[0], next_attempt_at=NOW - timedelta(seconds=1))

    await _stream_service(lost, source=source, repository=repository).tick()

    assert [note for note, _ in lost.published] == [NOTE]


async def test_뒤의_처리가_대기_구간을_다_덮으면_닫습니다() -> None:
    events = FakeLiveEvents()
    waiting = Attempt(RUN, NOTE, 1, 1, delivery_count=3).as_failed(
        "TimeoutError", next_attempt_at=NOW - timedelta(seconds=1)
    )
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)}, now=NOW)
    repository.log.extend([waiting, Attempt(RUN_2, NOTE, 1, 1).as_processed()])

    await _stream_service(
        events, source=FakeLiveSource((), {NOTE: _page()}), repository=repository
    ).tick()

    assert events.published == []
    assert repository.find(RUN).next_attempt_at is None  # type: ignore[union-attr]
    assert await repository.pending_note_ids() == ()


async def test_재처리_단계의_시도는_보고에_그_단계가_실립니다() -> None:
    repository = FakeLiveProgressRepository()
    for key in (RUN, RUN_2, parse_tsid("0K9GVJT2C4Q2F")):
        repository.log.append(Attempt(key, NOTE, 1, 1).as_failed("TimeoutError"))
    repository.progress[NOTE] = LiveProgress(NOTE, 0, None)
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")])

    report = await _service(
        runs=runs, repository=repository, run_keys=_RunKeys(parse_tsid("0K9GVJT2C4Q2G"))
    ).tick()

    assert report.notes[0].delivery is DeliveryPhase.REPROCESS


from heymoa.domain.value_objects.live_dispatch import DeliveryPhase  # noqa: E402


async def test_종료_사건은_경계를_저장한_뒤_ack_합니다() -> None:
    events = FakeLiveEvents()
    events.add_ended(NOTE, 1)
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, None)})

    await _stream_service(
        events, source=FakeLiveSource((), {NOTE: _page()}), repository=repository
    ).tick()

    assert events.pending(NOTE) == ()


async def test_재처리_요청은_다시_넣지_못하면_ack_하지_않습니다() -> None:
    events = FakeLiveEvents()
    events.add_reprocess(NOTE, 1, 1)
    events.mark_pending(NOTE)
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})

    class _Down(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
            raise LiveRetryableError("503")

    await _stream_service(events, source=_Down(), repository=repository).tick()

    assert len(events.pending(NOTE)) == 1
    assert events.published == []


async def test_긴_재처리_구간은_페이지를_넘겨_끝까지_다시_넣습니다() -> None:
    events = FakeLiveEvents()
    events.add_reprocess(NOTE, 1, 3)
    events.mark_pending(NOTE)
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 3, 3)})

    class _Paged(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
            nxt = after_sequence + 1
            return SegmentPage(NOTE, True, 3, (_segment(nxt),) if nxt <= 3 else ())

    await _stream_service(events, source=_Paged(), repository=repository).tick()

    assert [s.sequence for _, segs in events.published for s in segs] == [1, 2, 3]


async def test_스트림이_죽어도_REST_로_읽고_처리합니다() -> None:
    class _DeadStream(FakeLiveEvents):
        async def read_batch(self, note_id: Tsid) -> tuple[LiveEvent, ...]:
            raise ConnectionError("valkey down")

        async def pending_note_ids(self) -> tuple[Tsid, ...]:
            raise ConnectionError("valkey down")

    source = FakeLiveSource((_discovery(),), {NOTE: _page()})

    report = await _stream_service(_DeadStream(), source=source).tick()

    assert source.segment_calls == [(NOTE, 0)]
    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_새_대기_칸이_덮는_옛_대기_칸은_닫힙니다() -> None:
    old = Attempt(RUN, NOTE, 1, 1, delivery_count=3).as_failed("TimeoutError", next_attempt_at=NOW)
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, 1)})
    repository.log.append(old)
    newer = Attempt(RUN_2, NOTE, 1, 2, delivery_count=4)
    repository.progress[NOTE] = LiveProgress(NOTE, 1, 2)
    await repository.save_started(newer)

    await repository.record_failed(
        newer.as_failed("TimeoutError", next_attempt_at=NOW + timedelta(minutes=4)),
        advance_watermark=True,
    )

    assert repository.find(RUN).next_attempt_at is None  # type: ignore[union-attr]


from heymoa.application.dto.live.events import LiveEvent  # noqa: E402


async def test_목록에서_빠진_회의의_주기_기억은_버립니다() -> None:
    """끝나서 빠진 회의를 쌓아 두면 인스턴스 수명 동안 회의 수만큼 늘어납니다."""
    events = FakeLiveEvents()
    service = _stream_service(events)
    await service.tick()
    assert str(NOTE) in service._intake._relayed  # noqa: SLF001

    service._intake.retain(set())  # noqa: SLF001

    assert (service._intake._relayed, service._intake._reconciled) == ({}, {})  # noqa: SLF001


async def test_재처리_요청이_여럿이어도_처리_구간은_한_번만_읽습니다() -> None:
    """요청마다 다시 읽으면 요청 수만큼 같은 질의가 한 tick 에 나갑니다."""

    class _Counting(FakeLiveProgressRepository):
        reads = 0

        async def load_processed_ranges(self, note_id: Tsid) -> tuple[tuple[int, int], ...]:
            type(self).reads += 1
            return await super().load_processed_ranges(note_id)

    events = FakeLiveEvents()
    for _ in range(3):
        events.add_reprocess(NOTE, 1, 1)
    repository = _Counting({NOTE: LiveProgress(NOTE, 1, 1)})

    await _stream_service(
        events, source=FakeLiveSource((), {NOTE: _page()}), repository=repository
    ).tick()

    assert _Counting.reads == 1
