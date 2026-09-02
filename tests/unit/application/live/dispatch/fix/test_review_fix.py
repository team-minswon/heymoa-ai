from dataclasses import replace

import pytest
from tests.doubles.live_context import (
    FakeApplyRequestWriter,
    FakeContextClassifier,
    FakeLiveProgressRepository,
)
from tests.unit.application.live.dispatch.data import (
    NOTE,
    NOW,
    PAYLOAD,
    PAYLOAD_HASH,
    RUN,
    _attempt,
    _Clock,
    _result,
    _snapshot,
)
from tests.unit.application.live.dispatch.fakes import _ScriptedRuns, _service
from tests.unit.application.live.dispatch.fix.helpers import RecordingSource

from heymoa.application.dto.live_dispatch import (
    ApplyResult,
    LiveProgress,
    MeetingDiscovery,
    PreparedApply,
    PreparedAttempt,
)
from heymoa.application.dto.live_segments import SegmentPage
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus


async def test_run_timestamp는_payload_전에_millisecond로_절삭합니다() -> None:
    started = NOW.replace(microsecond=123456)
    completed = NOW.replace(microsecond=654321)
    writer = FakeApplyRequestWriter(PreparedApply(PAYLOAD, PAYLOAD_HASH))

    await _service(
        writer=writer,
        clock=_Clock(NOW, started, completed),
    ).tick()

    assert writer.calls[0][3:] == (
        started.replace(microsecond=123000),
        completed.replace(microsecond=654000),
    )


@pytest.mark.parametrize(
    "status",
    [AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT],
)
async def test_completed_progress의_PREPARED와_UNKNOWN은_GET_first로_복구합니다(
    status: AttemptStatus,
) -> None:
    progress = LiveProgress(NOTE, 1, 1)
    attempt = _attempt(status)
    repository = FakeLiveProgressRepository(progress={NOTE: progress}, attempts={NOTE: attempt})
    source = RecordingSource((MeetingDiscovery(NOTE, True, 1, 1),))
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert runs.recovery_calls == [(NOTE, RUN.to_string(), PAYLOAD_HASH)]
    assert source.segment_calls == []
    assert NOTE not in repository.attempts


async def test_completed_progress의_RETRYABLE은_같은_attempt를_재개합니다() -> None:
    progress = LiveProgress(NOTE, 1, 1)
    attempt = _attempt(
        AttemptStatus.RETRYABLE_FAILURE,
        retry_count=1,
        payload=None,
        payload_hash=None,
    )
    repository = FakeLiveProgressRepository(progress={NOTE: progress}, attempts={NOTE: attempt})
    source = RecordingSource((MeetingDiscovery(NOTE, True, 1, 1),))
    snapshot = replace(
        _snapshot(),
        meeting_ended=True,
        boundary_sequence=1,
    )
    runs = _ScriptedRuns(
        snapshots=[snapshot],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )

    await _service(source=source, runs=runs, repository=repository).tick()

    assert runs.snapshot_calls == [(NOTE, 1, 1)]
    assert source.segment_calls == []
    assert NOTE not in repository.attempts


def _unresolved(status: AttemptStatus) -> PreparedAttempt:
    if status is AttemptStatus.RETRYABLE_FAILURE:
        return _attempt(status, retry_count=1, payload=None, payload_hash=None)
    return _attempt(status)


@pytest.mark.parametrize(
    "status",
    [
        AttemptStatus.PREPARED,
        AttemptStatus.UNKNOWN_APPLY_RESULT,
        AttemptStatus.RETRYABLE_FAILURE,
    ],
)
@pytest.mark.parametrize(
    "discovery",
    [
        MeetingDiscovery(NOTE, False, 2, None),
        MeetingDiscovery(NOTE, True, 2, 2),
        MeetingDiscovery(NOTE, False, 0, None),
    ],
)
async def test_persisted_boundary와_불일치한_discovery는_unresolved보다_먼저_차단합니다(
    status: AttemptStatus,
    discovery: MeetingDiscovery,
) -> None:
    progress = LiveProgress(NOTE, 0, 1)
    attempt = _unresolved(status)
    repository = FakeLiveProgressRepository(progress={NOTE: progress}, attempts={NOTE: attempt})
    source = RecordingSource((discovery,))
    runs = _ScriptedRuns()
    classifier = FakeContextClassifier(_result())
    writer = FakeApplyRequestWriter(PreparedApply(PAYLOAD, PAYLOAD_HASH))

    await _service(
        source=source,
        runs=runs,
        classifier=classifier,
        writer=writer,
        repository=repository,
    ).tick()

    saved = repository.progress[NOTE]
    assert saved.lane_status is LaneStatus.BLOCKED_CONTRACT
    assert repository.attempts[NOTE] == attempt
    assert source.segment_calls == []
    assert runs.snapshot_calls == []
    assert runs.recovery_calls == []
    assert runs.apply_calls == []
    assert classifier.calls == []
    assert writer.calls == []


async def test_watermark보다_작은_새_종료경계는_save전에_contract_lane을_막습니다() -> None:
    progress = LiveProgress(NOTE, 2, None)
    discovery = MeetingDiscovery(NOTE, True, 1, 1)
    page = SegmentPage(NOTE, True, 1, ())
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    source = RecordingSource((discovery,), {NOTE: page})

    await _service(source=source, repository=repository).tick()

    saved = repository.progress[NOTE]
    assert saved.watermark_sequence == 2
    assert saved.boundary_sequence is None
    assert saved.lane_status is LaneStatus.BLOCKED_CONTRACT
    assert saved.lane_failure == "LiveContractError"
