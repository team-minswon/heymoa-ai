from dataclasses import replace

import pytest
from tests.doubles.live_context import FakeContextClassifier, FakeLiveProgressRepository
from tests.unit.application.live.dispatch.data import (
    NOTE,
    RUN,
    _attempt,
    _discovery,
    _page,
    _result,
    _snapshot,
)
from tests.unit.application.live.dispatch.fakes import _ScriptedRuns, _service
from tests.unit.application.live.dispatch.fix.helpers import (
    RecordingSingleFlight,
    RecordingSource,
)

from heymoa.application.dto.live.dispatch import (
    ApplyResult,
    LiveProgress,
    MeetingDiscovery,
)
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus


async def test_disabled_tick은_discovery와_local_repository를_부르지_않습니다() -> None:
    source = RecordingSource((_discovery(),), {NOTE: _page()})
    repository = FakeLiveProgressRepository()

    await _service(source=source, repository=repository, enabled=False).tick()

    assert source.discovery_calls == 0
    assert source.segment_calls == []
    assert repository.progress == {}


async def test_discovery에_없는_local_PREPARED는_GET_first로_복구합니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    source = RecordingSource()
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert source.discovery_calls == 1
    assert source.segment_calls == []
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]


async def test_discovery_retryable_failure에도_local_incomplete를_처리합니다() -> None:
    repository = FakeLiveProgressRepository(progress={NOTE: LiveProgress(NOTE, 0, None)})
    source = RecordingSource(pages={NOTE: _page()}, discovery_error=LiveRetryableError("down"))
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert source.segment_calls == [(NOTE, 0)]
    assert runs.apply_calls


@pytest.mark.parametrize("error", [LiveAuthError("auth"), LiveContractError("contract")])
async def test_global_failure은_note_call과_lane_mutation없이_fail_closed합니다(
    error: BaseException,
) -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = FakeLiveProgressRepository(attempts={NOTE: attempt})
    source = RecordingSource(discovery_error=error)
    runs = _ScriptedRuns(recoveries=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert source.segment_calls == []
    assert runs.recovery_calls == []
    assert repository.progress[NOTE].lane_status.value == "ACTIVE"


@pytest.mark.parametrize(
    "discovery",
    [
        MeetingDiscovery(NOTE, meeting_ended=True, max_sequence=2, boundary_sequence=None),
        MeetingDiscovery(NOTE, meeting_ended=False, max_sequence=2, boundary_sequence=2),
        MeetingDiscovery(NOTE, meeting_ended=True, max_sequence=2, boundary_sequence=1),
    ],
)
async def test_discovery_종료_상태와_경계가_어긋나면_주기를_멈춥니다(
    discovery: MeetingDiscovery,
) -> None:
    source = RecordingSource((discovery,), {NOTE: _page()})

    report = await _service(source=source).tick()

    assert (report.discovery_blocked, source.segment_calls) == (True, [])


async def test_discovery_local_중복은_lock과_처리를_한_번만_수행합니다() -> None:
    repository = FakeLiveProgressRepository(progress={NOTE: LiveProgress(NOTE, 0, None)})
    source = RecordingSource((_discovery(),), {NOTE: _page()})
    running = RecordingSingleFlight()
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(
        source=source,
        runs=runs,
        repository=repository,
        running=running,
    ).tick()

    assert running.calls == [str(NOTE)]
    assert source.discovery_calls == 1
    assert source.segment_calls == [(NOTE, 0)]


async def test_completed_note는_note_scoped_외부호출이_없습니다() -> None:
    progress = LiveProgress(NOTE, 1, 1)
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    source = RecordingSource((MeetingDiscovery(NOTE, True, 1, 1),), {NOTE: _page()})
    runs = _ScriptedRuns()

    await _service(source=source, runs=runs, repository=repository).tick()

    assert source.segment_calls == []
    assert runs.snapshot_calls == []
    assert runs.recovery_calls == []


async def test_note_RuntimeError를_격리하고_다음_note를_처리합니다() -> None:
    other = parse_tsid("0K9GVJT2C4Q2D")
    discoveries = (_discovery(), MeetingDiscovery(other, False, 1, None))
    pages: dict[Tsid, SegmentPage | BaseException] = {
        NOTE: RuntimeError("broken"),
        other: replace(_page(), note_id=other),
    }
    source = RecordingSource(discoveries, pages)
    other_snapshot = replace(_snapshot(), note_id=other)
    runs = _ScriptedRuns(
        snapshots=[other_snapshot],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )
    classifier = FakeContextClassifier(_result())

    await _service(source=source, runs=runs, classifier=classifier).tick()

    assert source.segment_calls == [(NOTE, 0), (other, 0)]
    assert runs.apply_calls[0][0] == other
