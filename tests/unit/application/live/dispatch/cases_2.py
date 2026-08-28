# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *


async def test_payload전_retry가_성공하면_같은_row를_PREPARED로_승격합니다() -> None:
    retry = _attempt(
        AttemptStatus.RETRYABLE_FAILURE,
        retry_count=1,
        payload=None,
        payload_hash=None,
    )
    repository = _RecordingRepository(attempts={NOTE: retry})
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)])
    classifier = FakeContextClassifier(_result())
    run_keys = _RunKeys(parse_tsid("0K9GVJT2C4Q2D"))

    await _service(
        runs=runs,
        classifier=classifier,
        repository=repository,
        run_keys=run_keys,
        clock=_Clock(NOW, COMPLETED),
    ).tick()

    assert run_keys.calls == 0
    assert classifier.calls == [(_snapshot(), RUN.to_string())]
    attempt = repository.commits[0][0]
    assert (attempt.run_key, attempt.retry_count, attempt.status) == (
        RUN,
        1,
        AttemptStatus.PREPARED,
    )
    assert repository.prepared_saves == []
    assert repository.promotions == [attempt]


async def test_active_retry중_회의가_끝나면_boundary를_저장하고_같은_runKey로_재개합니다() -> None:
    retry = _attempt(
        AttemptStatus.RETRYABLE_FAILURE,
        retry_count=1,
        payload=None,
        payload_hash=None,
    )
    repository = _RecordingRepository(attempts={NOTE: retry})
    ended = MeetingDiscovery(NOTE, True, 1, 1)
    source = FakeLiveSource((ended,), {NOTE: SegmentPage(NOTE, True, 1, ())})
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1, max_sequence=1)
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(
        source=source,
        runs=runs,
        repository=repository,
        clock=_Clock(NOW, COMPLETED),
    ).tick()

    assert source.segment_calls == []
    assert (await repository.get(NOTE)).boundary_sequence == 1  # type: ignore[union-attr]
    assert repository.commits[0][0].run_key == RUN


async def test_PREPARED_recovery는_discovery_boundary를_저장하지_않고_GET_first입니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    ended = MeetingDiscovery(NOTE, True, 1, 1)
    source = FakeLiveSource((ended,), {NOTE: SegmentPage(NOTE, True, 1, ())})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])
    classifier = FakeContextClassifier(_result())

    await _service(
        source=source,
        runs=runs,
        classifier=classifier,
        repository=repository,
    ).tick()

    assert source.segment_calls == []
    assert classifier.calls == []
    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]
    assert (await repository.get(NOTE)).boundary_sequence is None  # type: ignore[union-attr]


async def test_retry_snapshot이_바뀌어도_runKey를_유지하고_final_snapshot만_codec에_갑니다() -> (
    None
):
    changed = replace(_snapshot(), snapshot_key="c" * 64)
    runs = _ScriptedRuns(
        snapshots=[_snapshot(), changed],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = _ScriptedClassifier([LiveRetryableError("model"), _result()])
    codec = _ScriptedCodec([PreparedApply(PAYLOAD, PAYLOAD_HASH)])
    repository = FakeLiveProgressRepository()
    run_keys = _RunKeys(RUN)
    service = _service(
        runs=runs,
        classifier=classifier,
        codec=codec,
        repository=repository,
        run_keys=run_keys,
        clock=_Clock(NOW, NOW, NOW, COMPLETED),
    )

    await service.tick()
    await service.tick()

    assert run_keys.calls == 1
    assert classifier.calls == [(_snapshot(), RUN.to_string()), (changed, RUN.to_string())]
    assert codec.calls == [(changed, _result(), RUN.to_string(), NOW, COMPLETED)]
    assert runs.apply_calls == [(NOTE, RUN.to_string(), PAYLOAD)]


async def test_첫_snapshot_409는_attempt를_만들지_않습니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[LiveSnapshotRequeryError("stale")])

    await _service(runs=runs, repository=repository).tick()

    assert repository.attempts == {}
    assert repository.commits == []


async def test_retry_row의_snapshot_409는_STALE_null로_닫습니다() -> None:
    retry = _attempt(
        AttemptStatus.RETRYABLE_FAILURE,
        retry_count=1,
        payload=None,
        payload_hash=None,
    )
    repository = FakeLiveProgressRepository(attempts={NOTE: retry})
    runs = _ScriptedRuns(snapshots=[LiveSnapshotRequeryError("stale")])

    await _service(runs=runs, repository=repository).tick()

    attempt, status, _, watermark = repository.commits[0]
    assert (attempt.payload, status, watermark) == (None, AttemptStatus.STALE, None)
    assert NOTE not in repository.attempts


@pytest.mark.parametrize(
    ("apply_status", "attempt_status", "failure", "watermark"),
    [
        (ApplyStatus.APPLIED, AttemptStatus.PROCESSED, None, 1),
        (ApplyStatus.PARTIAL_RECORDED, AttemptStatus.PROCESSED, None, 1),
        (ApplyStatus.REJECTED_OUTPUT, AttemptStatus.ABANDONED, "REJECTED_OUTPUT", 1),
        (ApplyStatus.REJECTED_STALE, AttemptStatus.STALE, None, None),
    ],
)
async def test_apply_result만_processed_abandoned_watermark를_전진합니다(
    apply_status: ApplyStatus,
    attempt_status: AttemptStatus,
    failure: str | None,
    watermark: int | None,
) -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(apply_status)])

    await _service(runs=runs, repository=repository).tick()

    assert repository.commits[0][1:] == (attempt_status, failure, watermark)


async def test_recovery_REJECTED_OUTPUT도_같은_terminal_reason을_기록합니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.REJECTED_OUTPUT)])

    await _service(runs=runs, repository=repository).tick()

    assert repository.commits[0][1:] == (
        AttemptStatus.ABANDONED,
        "REJECTED_OUTPUT",
        attempt.to_sequence,
    )


async def test_recovery_IN_PROGRESS는_같은_runKey로_다시_PUT합니다() -> None:
    """**server 가 apply 중에 죽은 자리입니다.**

    run row 만 남고 그것을 끝낼 워치독이 server 에 없습니다. 기다리면 그 회의의 watermark 가
    영원히 안 움직입니다. 다시 PUT 하면 server 가 이어서 적용합니다.
    """
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )

    await _service(runs=runs, repository=repository).tick()

    assert runs.apply_calls == [(NOTE, RUN.to_string(), PAYLOAD)]


async def test_apply_UNKNOWN은_watermark를_유지하고_다음_tick에_GET_first입니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[LiveUnknownApplyResultError("unknown")],
        recoveries=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = FakeContextClassifier(_result())
    service = _service(runs=runs, classifier=classifier, repository=repository)

    await service.tick()
    assert repository.attempts[NOTE].status is AttemptStatus.UNKNOWN_APPLY_RESULT
    assert repository.commits[0][1:] == (
        AttemptStatus.UNKNOWN_APPLY_RESULT,
        "LiveUnknownApplyResultError",
        None,
    )
    await service.tick()

    assert len(classifier.calls) == 1
    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]
    assert await repository.get(NOTE) == LiveProgress(NOTE, 1, None)


async def test_재전송이_실패하면_다음_tick들을_쉽니다() -> None:
    """**막는 것은 증폭입니다.** 매 tick 밀면 server 장애에 요청이 두 배로 얹힙니다."""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)] * 8,
        applies=[LiveRetryableError("put 500")] * 8,
    )
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    assert len(runs.apply_calls) == 2


async def test_재전송을_쉬어도_분석_구간을_안_버립니다() -> None:
    """**`ABANDONED` 는 watermark 를 전진시킵니다.** server 고장으로 구간을 잃으면 안 됩니다."""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)] * 8,
        applies=[LiveRetryableError("put 500")] * 8,
    )
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    assert repository.commits == []


async def test_server가_돌아오면_쉬던_것이_이어집니다() -> None:
    """쉬는 것은 상한이 아니라 간격이라, 고쳐지는 순간 저절로 붙습니다."""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)] * 8,
        applies=[LiveRetryableError("put 500"), ApplyResult(ApplyStatus.APPLIED)],
    )
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    assert [c[1] for c in repository.commits] == [AttemptStatus.PROCESSED]


async def test_RUN_NOT_FOUND_재PUT도_같은_간격을_탑니다() -> None:
    """**404 도 재전송입니다.** 한쪽만 쉬면 다른 쪽으로 같은 증폭이 납니다."""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[None] * 8, applies=[LiveRetryableError("put 500")] * 8)
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    assert len(runs.apply_calls) == 2
