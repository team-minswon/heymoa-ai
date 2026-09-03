from dataclasses import replace

import pytest
from tests.doubles.live_context import FakeContextClassifier, FakeLiveProgressRepository
from tests.unit.application.live.dispatch.data import (
    NOTE,
    NOW,
    SEGMENT,
    _discovery,
    _page,
    _result,
    _snapshot,
)
from tests.unit.application.live.dispatch.fakes import _ScriptedRuns, _service
from tests.unit.application.live.dispatch.fix.helpers import RecordingSource

from heymoa.application.dto.live.dispatch import (
    ApplyResult,
    LiveProgress,
    MeetingDiscovery,
)
from heymoa.application.dto.live.segments import CommittedSegment, SegmentPage
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, LaneStatus


async def test_discovery_max_이후_snapshot_max_증가를_허용합니다() -> None:
    snapshot = replace(_snapshot(), max_sequence=2)
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(runs=runs).tick()

    assert runs.apply_calls


async def test_discovery_active_이후_page_ended를_허용하고_boundary를_저장합니다() -> None:
    ended_page = replace(_page(), meeting_ended=True, boundary_sequence=1)
    source = RecordingSource((_discovery(),), {NOTE: ended_page})
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1)
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert repository.commits[0][1] is not None
    assert repository.progress[NOTE].boundary_sequence == 1


class _BoundaryCheckingClassifier(FakeContextClassifier):
    def __init__(self, repository: FakeLiveProgressRepository) -> None:
        super().__init__(_result())
        self.repository = repository

    async def classify(self, snapshot, *, run_key):  # type: ignore[no-untyped-def]
        assert self.repository.progress[NOTE].boundary_sequence == 1
        return await super().classify(snapshot, run_key=run_key)


async def test_page_active_snapshot_ended_boundary를_classifier_전에_저장합니다() -> None:
    repository = FakeLiveProgressRepository()
    classifier = _BoundaryCheckingClassifier(repository)
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1)
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(runs=runs, repository=repository, classifier=classifier).tick()

    assert classifier.calls


@pytest.mark.parametrize(
    "discovery",
    [
        MeetingDiscovery(NOTE, False, 1, None),
        MeetingDiscovery(NOTE, True, 2, 2),
    ],
)
async def test_persisted_boundary_이후_discovery_회귀를_block합니다(
    discovery: MeetingDiscovery,
) -> None:
    progress = LiveProgress(NOTE, 0, 1)
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    source = RecordingSource((discovery,), {NOTE: _page()})

    await _service(source=source, repository=repository).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert source.segment_calls == []


@pytest.mark.parametrize(
    "page",
    [
        _page(),
        SegmentPage(NOTE, True, 2, (CommittedSegment(SEGMENT, 1, "가" * 150, NOW),)),
        SegmentPage(
            NOTE,
            True,
            1,
            (
                CommittedSegment(SEGMENT, 1, "가" * 75, NOW),
                CommittedSegment(SEGMENT, 2, "나" * 75, NOW),
            ),
        ),
    ],
)
async def test_persisted_boundary_이후_page_회귀를_block합니다(page: SegmentPage) -> None:
    progress = LiveProgress(NOTE, 0, 1)
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    source = RecordingSource(pages={NOTE: page})

    await _service(source=source, repository=repository).tick()

    assert repository.progress[NOTE].boundary_sequence == 1
    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_ended_incomplete_empty_page를_contract_block합니다() -> None:
    progress = LiveProgress(NOTE, 0, 2)
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    page = SegmentPage(NOTE, True, 2, ())
    source = RecordingSource(pages={NOTE: page})

    await _service(source=source, repository=repository).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT


async def test_active_page를_global_completion으로_추정하지_않습니다() -> None:
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(runs=runs, repository=repository).tick()

    assert repository.progress[NOTE].boundary_sequence is None


async def test_snapshot_max는_page의_마지막_sequence_이상이어야_합니다() -> None:
    second = CommittedSegment(SEGMENT, 2, "나" * 75, NOW)
    page = replace(
        _page(),
        segments=(CommittedSegment(SEGMENT, 1, "가" * 75, NOW), second),
    )
    source = RecordingSource((_discovery(),), {NOTE: page})
    snapshot = replace(_snapshot(), to_sequence=2, max_sequence=1)
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(snapshots=[snapshot])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT


@pytest.mark.parametrize(
    "snapshot",
    [
        replace(_snapshot(), max_sequence=2),
        replace(_snapshot(), meeting_ended=True, boundary_sequence=3, max_sequence=3),
        replace(_snapshot(), meeting_ended=True, boundary_sequence=1),
    ],
)
async def test_persisted_boundary_이후_snapshot_회귀를_block합니다(snapshot) -> None:  # type: ignore[no-untyped-def]
    progress = LiveProgress(NOTE, 0, 2)
    repository = FakeLiveProgressRepository(progress={NOTE: progress})
    page = SegmentPage(
        NOTE,
        True,
        2,
        (
            CommittedSegment(SEGMENT, 1, "가" * 75, NOW),
            CommittedSegment(SEGMENT, 2, "나" * 75, NOW),
        ),
    )
    source = RecordingSource(pages={NOTE: page})
    runs = _ScriptedRuns(snapshots=[replace(snapshot, to_sequence=2)])

    await _service(source=source, runs=runs, repository=repository).tick()

    assert repository.progress[NOTE].boundary_sequence == 2
    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT
