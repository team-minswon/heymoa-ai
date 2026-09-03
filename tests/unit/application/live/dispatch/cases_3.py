# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *


async def test_PREPARED_PUT_connect_failure는_count없이_보존하고_GET_first로_복구합니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[LiveRetryableError("connect")],
        recoveries=[ApplyResult(ApplyStatus.APPLIED)],
    )
    service = _service(runs=runs, repository=repository)

    await service.tick()
    assert repository.attempts[NOTE].status is AttemptStatus.PREPARED
    assert repository.attempts[NOTE].retry_count == 0
    await service.tick()

    assert len(runs.snapshot_calls) == 1
    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]


@pytest.mark.parametrize(
    ("error", "lane_status"),
    [
        (LiveAuthError("auth"), LaneStatus.BLOCKED_AUTH),
        (LiveContractError("contract"), LaneStatus.BLOCKED_CONTRACT),
    ],
)
async def test_apply_block은_PREPARED를_보존하고_resume뒤_GET_first입니다(
    error: BaseException,
    lane_status: LaneStatus,
) -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[error],
        recoveries=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = FakeContextClassifier(_result())
    service = _service(runs=runs, classifier=classifier, repository=repository)

    await service.tick()
    assert repository.attempts[NOTE].status is AttemptStatus.PREPARED
    assert (await repository.load_progress(NOTE)).lane_status is lane_status  # type: ignore[union-attr]
    await service.tick()
    assert runs.recovery_calls == []
    await repository.resume_lane(NOTE)
    await service.tick()

    assert len(classifier.calls) == 1
    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]


async def test_stale_terminal_다음_tick은_새_runKey_bytes만_PUT합니다() -> None:
    next_run = parse_tsid("0K9GVJT2C4Q2D")
    new_payload = b'{"runKey":"0K9GVJT2C4Q2D"}'
    new_hash = "d" * 64
    runs = _ScriptedRuns(
        snapshots=[_snapshot(), replace(_snapshot(), snapshot_key="c" * 64)],
        applies=[
            ApplyResult(ApplyStatus.REJECTED_STALE),
            ApplyResult(ApplyStatus.APPLIED),
        ],
    )
    writer = _ScriptedWriter(
        [PreparedApply(PAYLOAD, PAYLOAD_HASH), PreparedApply(new_payload, new_hash)]
    )
    run_keys = _RunKeys(RUN, next_run)
    service = _service(
        runs=runs,
        writer=writer,
        run_keys=run_keys,
        clock=_Clock(NOW, NOW, COMPLETED, NOW, NOW, COMPLETED),
    )

    await service.tick()
    await service.tick()

    assert runs.recovery_calls == []
    assert runs.apply_calls == [
        (NOTE, RUN.to_string(), PAYLOAD),
        (NOTE, next_run.to_string(), new_payload),
    ]


@pytest.mark.parametrize(
    ("error", "lane_status"),
    [
        (LiveAuthError("auth"), LaneStatus.BLOCKED_AUTH),
        (LiveContractError("contract"), LaneStatus.BLOCKED_CONTRACT),
        (LiveSnapshotStoppedError("missing"), LaneStatus.STOPPED_NOT_FOUND),
    ],
)
async def test_pre_snapshot_block은_lane만_막고_attempt를_만들지_않습니다(
    error: BaseException,
    lane_status: LaneStatus,
) -> None:
    repository = FakeLiveProgressRepository()

    await _service(source=_FailingSource(error), repository=repository).tick()

    assert repository.attempts == {}
    progress = await repository.load_progress(NOTE)
    assert progress is not None
    assert progress.lane_status is lane_status
    assert progress.watermark_sequence == 0


@pytest.mark.parametrize(
    "page",
    [
        replace(_page(), note_id=parse_tsid("0K9GVJT2C4Q2D")),
        replace(_page(), meeting_ended=True, boundary_sequence=1),
    ],
)
async def test_segments_note_boundary_mismatch는_contract_lane만_막습니다(
    page: SegmentPage,
) -> None:
    repository = FakeLiveProgressRepository()
    source = FakeLiveSource((_discovery(),), {NOTE: page})

    await _service(source=source, repository=repository).tick()

    assert repository.attempts == {}
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


async def test_종료_boundary가_남았는데_page가_비면_contract_lane을_막습니다() -> None:
    repository = FakeLiveProgressRepository()
    discovery = MeetingDiscovery(NOTE, True, 5, 5)
    page = SegmentPage(NOTE, True, 5, ())
    source = FakeLiveSource((discovery,), {NOTE: page})

    await _service(source=source, repository=repository).tick()

    progress = await repository.load_progress(NOTE)
    assert progress is not None
    assert progress.watermark_sequence == 0
    assert progress.lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_snapshot_note_mismatch는_contract_lane만_막습니다() -> None:
    repository = FakeLiveProgressRepository()
    wrong = replace(_snapshot(), note_id=parse_tsid("0K9GVJT2C4Q2D"))
    runs = _ScriptedRuns(snapshots=[wrong])

    await _service(runs=runs, repository=repository).tick()

    assert repository.attempts == {}
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("error", "lane_status"),
    [
        (LiveAuthError("auth"), LaneStatus.BLOCKED_AUTH),
        (LiveSnapshotStoppedError("missing"), LaneStatus.STOPPED_NOT_FOUND),
    ],
)
async def test_snapshot_block은_lane만_막고_attempt를_만들지_않습니다(
    error: BaseException,
    lane_status: LaneStatus,
) -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[error])

    await _service(runs=runs, repository=repository).tick()

    assert repository.attempts == {}
    assert (await repository.load_progress(NOTE)).lane_status is lane_status  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "snapshot",
    [
        replace(
            _snapshot(),
            meeting_ended=True,
            boundary_sequence=2,
        ),
        replace(_snapshot(), max_sequence=0),
    ],
)
async def test_snapshot_state_max_mismatch는_contract_lane만_막습니다(
    snapshot: ClassificationSnapshot,
) -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[snapshot])

    await _service(runs=runs, repository=repository).tick()

    assert repository.attempts == {}
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


async def test_segments가_discovery_max를_넘으면_contract_lane만_막습니다() -> None:
    repository = FakeLiveProgressRepository()
    page = replace(
        _page(),
        segments=(CommittedSegment(SEGMENT, 2, "가" * 150, NOW),),
    )
    source = FakeLiveSource((_discovery(),), {NOTE: page})

    await _service(source=source, repository=repository).tick()

    assert repository.attempts == {}
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


async def test_segments_sequence_gap은_contract_lane만_막습니다() -> None:
    repository = FakeLiveProgressRepository()
    page = replace(
        _page(),
        segments=(
            CommittedSegment(SEGMENT, 1, "가" * 150, NOW),
            CommittedSegment(parse_tsid("0K9GVJT2C4Q2D"), 3, "나" * 150, NOW),
        ),
    )
    discovery = replace(_discovery(), max_sequence=3)
    source = FakeLiveSource((discovery,), {NOTE: page})

    await _service(source=source, repository=repository).tick()

    assert repository.attempts == {}
    assert (await repository.load_progress(NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]
