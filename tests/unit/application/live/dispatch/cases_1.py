# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *


async def test_한_runKey로_PREPARED를_저장한_뒤_apply하고_watermark를_전진합니다() -> None:
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = FakeLiveRuns(_snapshot(), apply_result=ApplyResult(ApplyStatus.APPLIED))
    classifier = FakeContextClassifier(_result())
    writer = FakeApplyRequestWriter(PreparedApply(PAYLOAD, PAYLOAD_HASH))
    repository = _RecordingRepository()
    run_keys = _RunKeys(RUN)
    deadlines = _Deadlines()
    service = _service(
        source=source,
        runs=runs,
        classifier=classifier,
        writer=writer,
        repository=repository,
        clock=_Clock(NOW, NOW, COMPLETED),
        run_keys=run_keys,
        deadlines=deadlines,
    )

    await service.tick()

    assert run_keys.calls == 1
    run_wire = RUN.to_string()
    assert classifier.calls == [(_snapshot(), run_wire)]
    assert writer.calls == [(_snapshot(), _result(), run_wire, NOW, COMPLETED)]
    assert runs.apply_calls == [(NOTE, run_wire, PAYLOAD)]
    _assert_committed_success(repository)
    assert deadlines.calls == [8.0]
    assert len(repository.prepared_saves) == 1
    assert repository.retry_saves == []


def _assert_committed_success(repository: _RecordingRepository) -> None:
    attempt, status, failure, watermark = repository.commits[0]
    assert (attempt.run_key, attempt.status, attempt.payload_hash) == (
        RUN,
        AttemptStatus.PREPARED,
        PAYLOAD_HASH,
    )
    assert (status, failure, watermark) == (AttemptStatus.PROCESSED, None, 1)


@pytest.mark.parametrize("status", [AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT])
async def test_PREPARED와_UNKNOWN은_classifier없이_recovery부터_조회합니다(
    status: AttemptStatus,
) -> None:
    attempt = _attempt(status)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])
    classifier = FakeContextClassifier(_result())

    await _service(runs=runs, classifier=classifier, repository=repository).tick()

    assert classifier.calls == []
    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]
    assert runs.apply_calls == []
    assert repository.commits[0][1:] == (AttemptStatus.PROCESSED, None, 1)


async def test_recovery_404일_때만_같은_runKey와_exact_bytes로_PUT합니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[None], applies=[ApplyResult(ApplyStatus.PARTIAL_RECORDED)])

    await _service(runs=runs, repository=repository).tick()

    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]
    assert runs.apply_calls == [(NOTE, RUN.to_string(), PAYLOAD)]
    assert repository.commits[0][1:] == (AttemptStatus.PROCESSED, None, 1)


async def test_recovery_일시_실패는_attempt와_watermark를_그대로_둡니다() -> None:
    attempt = _attempt(AttemptStatus.UNKNOWN_APPLY_RESULT)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[LiveRecoveryTransientError("잠시 실패")])

    await _service(runs=runs, repository=repository).tick()

    # 재전송 횟수만 오르고 나머지는 그대로입니다 — 그것이 보존의 뜻입니다.
    assert repository.attempts[NOTE] == replace(attempt, republish_count=1)
    assert repository.commits == []
    assert runs.apply_calls == []


async def test_recovery는_payload전_예산을_안_깎고_cycle마다_fresh_deadline을_씁니다() -> None:
    """**두 예산은 따로입니다.** recovery 실패는 `republish_count` 만 올립니다 —
    합치면 payload 전에 실패한 attempt 가 첫 재전송에 바로 포기됩니다."""
    attempt = _attempt(AttemptStatus.UNKNOWN_APPLY_RESULT)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[LiveRecoveryTransientError("temporary") for _ in range(2)]
        + [ApplyResult(ApplyStatus.APPLIED)]
    )
    deadlines = _Deadlines()
    service = _service(runs=runs, repository=repository, deadlines=deadlines)

    for _ in range(3):
        await service.tick()

    assert (len(runs.recovery_calls), deadlines.calls) == (3, [8.0] * 3)
    assert repository.commits[0][1:] == (AttemptStatus.PROCESSED, None, 1)


@pytest.mark.parametrize(
    "lane_status",
    [LaneStatus.BLOCKED_AUTH, LaneStatus.BLOCKED_CONTRACT, LaneStatus.STOPPED_NOT_FOUND],
)
async def test_inactive_lane은_note_외부호출을_하지_않습니다(lane_status: LaneStatus) -> None:
    progress = LiveProgress(NOTE, 0, None, lane_status, "차단")
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = _ScriptedRuns()
    classifier = FakeContextClassifier(_result())

    await _service(
        source=source,
        runs=runs,
        classifier=classifier,
        repository=repository,
    ).tick()

    assert source.segment_calls == []
    assert runs.snapshot_calls == []
    assert runs.apply_calls == []
    assert runs.recovery_calls == []
    assert classifier.calls == []


async def test_lock을_못_잡으면_note_외부호출을_하지_않습니다() -> None:
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = _ScriptedRuns()

    await _service(source=source, runs=runs, running=Running(taken=True)).tick()

    assert source.segment_calls == []
    assert runs.snapshot_calls == []


async def test_payload전_실패는_같은_runKey로_누적하고_세번째에_포기합니다() -> None:
    service, repository, runs, run_keys, deadlines = _retry_scenario()

    await service.tick()
    _assert_first_retry(repository)
    await service.tick()
    assert repository.attempts[NOTE].retry_count == 2
    await service.tick()

    assert run_keys.calls == 1
    assert runs.snapshot_calls == [(NOTE, 1, 1)] * 3
    assert repository.commits[0][1:] == (
        AttemptStatus.ABANDONED,
        "LiveRetryableError",
        1,
    )
    assert NOTE not in repository.attempts
    assert deadlines.calls == [8.0, 8.0, 8.0, 8.0]
    await service.tick()
    assert runs.snapshot_calls == [(NOTE, 1, 1)] * 3


def _retry_scenario() -> tuple[
    LiveDispatchService,
    FakeLiveProgressRepository,
    _ScriptedRuns,
    _RunKeys,
    _Deadlines,
]:
    segment = CommittedSegment(SEGMENT, 1, "가" * 150, NOW)
    source = _PagingSource((segment,), boundary=1)
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[
            LiveRetryableError("첫 실패"),
            LiveRetryableError("둘째 실패"),
            LiveRetryableError("셋째 실패"),
        ]
    )
    run_keys = _RunKeys(RUN)
    deadlines = _Deadlines()
    return (
        _service(
            source=source,
            runs=runs,
            repository=repository,
            run_keys=run_keys,
            deadlines=deadlines,
            clock=_Clock(NOW, NOW, NOW),
        ),
        repository,
        runs,
        run_keys,
        deadlines,
    )


def _assert_first_retry(repository: FakeLiveProgressRepository) -> None:
    assert repository.attempts[NOTE] == replace(
        _attempt(
            AttemptStatus.RETRYABLE_FAILURE,
            retry_count=1,
            payload=None,
            payload_hash=None,
        ),
        failure="LiveRetryableError",
    )
