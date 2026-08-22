from dataclasses import replace

import pytest
from tests.doubles.live_context import FakeLiveProgressRepository
from tests.unit.application.live.dispatch.data import (
    NOTE,
    PAYLOAD_HASH,
    RUN,
    _attempt,
    _snapshot,
)
from tests.unit.application.live.dispatch.fakes import _ScriptedRuns, _service
from tests.unit.application.live.dispatch.fix.helpers import RecordingSource

from heymoa.application.dto.live_dispatch import (
    ApplyResult,
    LiveProgress,
    MeetingDiscovery,
    SegmentPage,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus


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
    source = RecordingSource()
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert runs.recovery_calls == [(NOTE, RUN, PAYLOAD_HASH)]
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
    source = RecordingSource()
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
