# ruff: noqa: F403, F405, I001
import logging

from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *
from tests.unit.application.live.dispatch.fix.helpers import RecordingSource
from tests.unit.application.live.dispatch.fix.deadline_helpers import (
    CycleDeadlines,
    OwnCancellation,
    RecordingRepository,
)

from heymoa.domain.value_objects.live_batching import BatchGate


async def test_처리한_note의_gate와_terminal_범위를_보고합니다() -> None:
    report = await _service(monotonic=_Monotonic(*(value / 1000 for value in range(16)))).tick()

    assert len(report.notes) == 1
    note = report.notes[0]
    assert (note.note_id, note.run_key) == (NOTE, RUN)
    assert (note.from_sequence, note.to_sequence) == (1, 1)
    assert note.gate is BatchGate.TOKEN
    assert note.attempt_status is AttemptStatus.PROCESSED
    assert note.lock_missed is False
    assert note.error_type is None
    assert note.timings.batch_wait_ms == 0
    assert note.timings.segments_fetch_ms == 1
    assert note.timings.snapshot_ms == 1
    assert note.timings.model_ms == 1
    assert note.timings.payload_prepare_ms == 1
    assert note.timings.prepared_persist_ms == 1
    assert note.timings.apply_ms == 1
    assert note.timings.unit_record_ms == 1
    assert note.timings.recovery_ms is None
    assert note.timings.total_ms == 15


async def test_lock_miss를_note_호출이나_실패로_세지_않고_보고합니다() -> None:
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = _ScriptedRuns()

    report = await _service(source=source, runs=runs, running=Running(taken=True)).tick()

    assert source.segment_calls == []
    assert runs.snapshot_calls == []
    assert len(report.notes) == 1
    note = report.notes[0]
    assert note.note_id == NOTE
    assert note.lock_missed is True
    assert note.attempt_status is None
    assert note.error_type is None


async def test_note_예외_본문을_로그에_남기지_않고_종류만_보고합니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = RecordingSource((_discovery(),), {NOTE: RuntimeError("private transcript")})

    with caplog.at_level(logging.ERROR):
        report = await _service(source=source).tick()

    assert "private transcript" not in caplog.text
    assert report.notes[0].error_type == "RuntimeError"


@pytest.mark.parametrize(
    "error",
    [LiveRetryableError("private transcript"), LiveContractError("private transcript")],
)
async def test_discovery_예외_본문을_로그에_남기지_않는다(
    error: BaseException,
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = RecordingSource(discovery_error=error)

    with caplog.at_level(logging.WARNING):
        await _service(source=source).tick()

    assert "private transcript" not in caplog.text


async def test_snapshot_retry를_durable_attempt와_같이_보고합니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("retry")])

    report = await _service(runs=runs, repository=repository).tick()

    note = report.notes[0]
    assert repository.attempts[NOTE].status is AttemptStatus.RETRYABLE_FAILURE
    assert note.attempt_status is AttemptStatus.RETRYABLE_FAILURE
    assert note.error_type == "LiveRetryableError"


async def test_세번째_retry는_durable_abandoned를_보고합니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("retry")] * 3)
    service = _service(runs=runs, repository=repository)

    await service.tick()
    await service.tick()
    report = await service.tick()

    assert repository.commits[-1][1] is AttemptStatus.ABANDONED
    assert report.notes[0].attempt_status is AttemptStatus.ABANDONED
    assert report.notes[0].error_type == "LiveRetryableError"


async def test_snapshot_timeout_reconciliation의_durable_retry를_보고합니다() -> None:
    repository = RecordingRepository()
    runs = _ScriptedRuns(snapshots=[OwnCancellation()])

    report = await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    assert report.notes[0].attempt_status is AttemptStatus.RETRYABLE_FAILURE
    assert report.notes[0].error_type == "CYCLE_TIMEOUT"


async def test_segment_contract_block을_durable_lane과_같이_보고합니다() -> None:
    repository = FakeLiveProgressRepository()
    source = RecordingSource(
        (_discovery(),),
        {NOTE: LiveContractError("private transcript")},
    )

    report = await _service(source=source, repository=repository).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert report.notes[0].error_type == "LiveContractError"


async def test_apply_failure_본문을_error_type으로_승격하지_않습니다() -> None:
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[ApplyResult(ApplyStatus.REJECTED_OUTPUT, "private transcript payload")],
    )

    report = await _service(runs=runs).tick()

    assert report.notes[0].attempt_status is AttemptStatus.ABANDONED
    assert report.notes[0].error_type is None
