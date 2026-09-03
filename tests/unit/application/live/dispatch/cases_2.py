# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.factories.policies import LANE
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
    assert (await repository.load_progress(NOTE)).boundary_sequence == 1  # type: ignore[union-attr]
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
    assert (await repository.load_progress(NOTE)).boundary_sequence is None  # type: ignore[union-attr]


async def test_retry_snapshot이_바뀌어도_runKey를_유지하고_final_snapshot만_codec에_갑니다() -> (
    None
):
    changed = replace(_snapshot(), snapshot_key="c" * 64)
    runs = _ScriptedRuns(
        snapshots=[_snapshot(), changed],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = _ScriptedClassifier([LiveRetryableError("model"), _result()])
    writer = _ScriptedWriter([PreparedApply(PAYLOAD, PAYLOAD_HASH)])
    repository = FakeLiveProgressRepository()
    run_keys = _RunKeys(RUN)
    service = _service(
        runs=runs,
        classifier=classifier,
        writer=writer,
        repository=repository,
        run_keys=run_keys,
        clock=_Clock(NOW, NOW, NOW, COMPLETED),
    )

    await service.tick()
    await service.tick()

    assert run_keys.calls == 1
    assert classifier.calls == [(_snapshot(), RUN.to_string()), (changed, RUN.to_string())]
    assert writer.calls == [(changed, _result(), RUN.to_string(), NOW, COMPLETED)]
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
        (ApplyStatus.REJECTED_INVALID, AttemptStatus.ABANDONED, None, 1),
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


async def test_REJECTED_INVALID는_거절_사유를_남기고_lane을_살립니다() -> None:
    """apply 거절은 **시도 하나**를 끝냅니다. lane 을 세우면 그 회의가 영구히 멈춥니다."""
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[ApplyResult(ApplyStatus.REJECTED_INVALID, "CONTEXT_APPLY_INVALID")],
    )

    await _service(runs=runs, repository=repository).tick()

    assert repository.commits[0][1:] == (AttemptStatus.ABANDONED, "CONTEXT_APPLY_INVALID", 1)
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.ACTIVE  # type: ignore[union-attr]


async def test_거절_사유가_지표에도_실립니다() -> None:
    """**원장에만 남으면 은폐입니다.** 목록에 없는 사유는 지표에서 none 이 됩니다."""
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[ApplyResult(ApplyStatus.REJECTED_INVALID, "CONTEXT_APPLY_INVALID")],
    )

    report = await _service(runs=runs, repository=repository).tick()

    assert report.notes[0].error_type == "CONTEXT_APPLY_INVALID"


def _rejected_then_next_batch() -> tuple[
    LiveDispatchService, FakeLiveProgressRepository, _PagingSource
]:
    """422 로 거절된 배치 하나가 있고, 그 뒤에 볼 발화가 한 줄 더 남은 회의입니다."""
    segments = (
        CommittedSegment(SEGMENT, 1, "가" * 150, NOW),
        CommittedSegment(parse_tsid("0K9GVJT2C4Q2E"), 2, "나" * 150, NOW),
    )
    source = _PagingSource(segments, boundary=2)
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_ended_snapshot(1), _ended_snapshot(2)],
        applies=[
            ApplyResult(ApplyStatus.REJECTED_INVALID, "CONTEXT_APPLY_INVALID"),
            ApplyResult(ApplyStatus.APPLIED),
        ],
    )
    service = _service(
        source=source,
        runs=runs,
        repository=repository,
        run_keys=_RunKeys(RUN, parse_tsid("0K9GVJT2C4Q2F")),
        clock=_Clock(*[NOW] * 8),
    )
    return service, repository, source


def _ended_snapshot(sequence: int) -> ClassificationSnapshot:
    return replace(
        _snapshot(),
        snapshot_key=str(sequence) * 64,
        meeting_ended=True,
        boundary_sequence=2,
        max_sequence=2,
        from_sequence=sequence,
        to_sequence=sequence,
    )


async def test_거절로_끝난_배치의_다음_배치는_정상_처리됩니다() -> None:
    """**lane 연속성이 이 이슈의 전부입니다.** 거절이 시도 하나를 끝내지 못하면 그 회의의
    실시간 분석이 영구히 멈춥니다 — 통합 스택에서 회의 두 건이 그렇게 섰습니다."""
    service, repository, _ = _rejected_then_next_batch()

    await service.tick()
    await service.tick()

    assert [commit[1] for commit in repository.commits] == [
        AttemptStatus.ABANDONED,
        AttemptStatus.PROCESSED,
    ]


async def test_거절된_구간을_다음_배치가_다시_읽지_않습니다() -> None:
    """watermark 가 `to_sequence` 로 전진해야 합니다. 안 그러면 같은 발화가 매 tick 다시
    분류되고, 결정적인 불변식 위반이라 매번 같은 422 를 받습니다."""
    service, _, source = _rejected_then_next_batch()

    await service.tick()
    await service.tick()

    assert source.segment_calls == [(NOTE, 0), (NOTE, 1)]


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
    assert await repository.load_progress(NOTE) == LiveProgress(NOTE, 1, None)


async def test_재전송_상한을_넘으면_ABANDONED로_전진합니다() -> None:
    """**뒤를 막지 않는 것이 목적입니다.** 미해결 attempt 가 남으면 그 note 의 다음 batch 가
    영원히 안 시작합니다. 포기 구간은 종료 뒤 재분류가 받습니다."""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)] * 8,
        applies=[LiveRetryableError("put 500")] * 8,
    )
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    # **리터럴 3입니다.** LANE.max_republish_failures 로 쓰면 상수를 바꿔도 양쪽이 같이 움직여서
    # 운영값의 회귀를 못 잡습니다.
    assert (len(runs.apply_calls), repository.commits[-1][1]) == (3, AttemptStatus.ABANDONED)


async def test_상한은_나가기_전에_셉니다() -> None:
    """**나갔다 온 뒤에 세면 결과 불명과 중간 종료가 상한을 우회합니다.**"""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)] * 8,
        applies=[LiveUnknownApplyResultError("결과 불명")] * 8,
    )
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    # 결과 불명은 매 tick UNKNOWN 으로 기록되고, 네 번째에 상한을 칩니다.
    assert repository.commits[-1][1] is AttemptStatus.ABANDONED


async def test_recovery_GET_실패도_상한을_탑니다() -> None:
    """**GET 이 server 장애의 첫 요청입니다.** 안 세면 그쪽으로 증폭이 그대로 납니다."""
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[LiveRecoveryTransientError("get 500")] * 8)
    service = _service(runs=runs, repository=repository)

    for _ in range(8):
        await service.tick()

    assert (len(runs.recovery_calls), repository.commits[-1][1]) == (4, AttemptStatus.ABANDONED)


async def test_payload_전_실패는_재전송_상한을_안_깎습니다() -> None:
    """**두 예산을 합치면 앞에서 두 번 실패한 attempt 가 첫 재전송에 바로 포기됩니다.**"""
    attempt = replace(_attempt(AttemptStatus.PREPARED), retry_count=LANE.max_republish_failures - 1)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(
        recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)] * 3,
        applies=[LiveRetryableError("put 500")] * 3,
    )
    service = _service(runs=runs, repository=repository)

    for _ in range(3):
        await service.tick()

    assert repository.commits == []


async def test_server가_돌아오면_상한_전에_이어집니다() -> None:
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


async def test_상한_뒤에도_server가_끝냈으면_그것을_따릅니다() -> None:
    """**우리 원장 commit 만 실패한 판입니다.** 상한을 GET 앞에 두면 적용된 run 을
    ABANDONED 로 덮습니다 — 그건 데이터를 뒤집는 것입니다."""
    attempt = replace(_attempt(AttemptStatus.PREPARED), republish_count=LANE.max_republish_failures)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(runs=runs, repository=repository).tick()

    assert repository.commits[-1][1] is AttemptStatus.PROCESSED


async def test_상한_소진은_그_사유로_기록합니다() -> None:
    """이전 실패를 그대로 두면 지표가 '상한 소진' 을 식별하지 못합니다."""
    attempt = replace(_attempt(AttemptStatus.PREPARED), republish_count=LANE.max_republish_failures)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)])

    await _service(runs=runs, repository=repository).tick()

    assert repository.commits[-1][2] == "REPUBLISH_EXHAUSTED"


async def test_상한_소진_사유가_지표에도_실립니다() -> None:
    """**원장에만 남으면 은폐입니다.** 목록에 없는 사유는 지표에서 none 이 됩니다."""
    attempt = replace(_attempt(AttemptStatus.PREPARED), republish_count=LANE.max_republish_failures)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.IN_PROGRESS)])

    report = await _service(runs=runs, repository=repository).tick()

    assert report.notes[0].error_type == "REPUBLISH_EXHAUSTED"
