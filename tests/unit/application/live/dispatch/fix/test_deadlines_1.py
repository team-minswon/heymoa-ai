from dataclasses import replace

from tests.unit.application.live.dispatch.data import (
    NOTE,
    NOW,
    _Clock,
    _Deadlines,
    _discovery,
    _page,
    _snapshot,
)
from tests.unit.application.live.dispatch.fakes import (
    _ScriptedClassifier,
    _ScriptedRuns,
    _service,
)
from tests.unit.application.live.dispatch.fix.deadline_helpers import (
    CycleDeadlines,
    FailingReconciliationRepository,
    OwnCancellation,
    RecordingRepository,
)
from tests.unit.application.live.dispatch.fix.helpers import RecordingSource

from heymoa.application.dto.live.dispatch import ApplyResult
from heymoa.application.dto.live.transitions import (
    BoundaryTransition,
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
)
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus


async def test_page_boundary_save는_별도_8초_cycle이고_snapshot은_fresh_8초입니다() -> None:
    deadlines = CycleDeadlines()
    page = replace(_page(), meeting_ended=True, boundary_sequence=1)
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1)
    source = RecordingSource((_discovery(),), {NOTE: page})
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    await _service(source=source, runs=runs, deadlines=deadlines).tick()

    assert deadlines.calls == [8.0, 8.0]


async def test_page_boundary_ack_timeout은_exact_boundary만_재생하고_분류하지_않습니다() -> None:
    repository = RecordingRepository(fail_on="boundary")
    deadlines = CycleDeadlines()
    page = replace(_page(), meeting_ended=True, boundary_sequence=1)
    source = RecordingSource((_discovery(),), {NOTE: page})
    runs = _ScriptedRuns()

    await _service(
        source=source,
        runs=runs,
        repository=repository,
        deadlines=deadlines,
        reconcile_deadlines=_Deadlines(),
    ).tick()

    assert repository.reconciliations == [BoundaryTransition(NOTE, 1)]
    assert runs.snapshot_calls == []
    assert repository.attempts == {}


async def test_page_boundary_ack_timeout_다음_tick은_persisted_boundary로_재개합니다() -> None:
    repository = RecordingRepository(fail_on="boundary")
    discovery = replace(_discovery(), meeting_ended=True, boundary_sequence=1)
    page = replace(_page(), meeting_ended=True, boundary_sequence=1)
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1)
    source = RecordingSource((discovery,), {NOTE: page})
    runs = _ScriptedRuns(
        snapshots=[snapshot],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )
    service = _service(
        source=source,
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    )

    await service.tick()
    assert runs.snapshot_calls == []
    await service.tick()

    assert len(runs.snapshot_calls) == 1
    assert repository.progress[NOTE].watermark_sequence == 1


async def test_page_boundary_reconciliation_failure는_lane_block으로_바꾸지_않습니다() -> None:
    repository = FailingReconciliationRepository(fail_on="boundary")
    page = replace(_page(), meeting_ended=True, boundary_sequence=1)
    source = RecordingSource((_discovery(),), {NOTE: page})

    await _service(
        source=source,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE
    assert repository.reconciliations == [BoundaryTransition(NOTE, 1)]


async def test_snapshot_own_timeout은_count1_CYCLE_TIMEOUT을_재생합니다() -> None:
    repository = RecordingRepository()
    runs = _ScriptedRuns(snapshots=[OwnCancellation()])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert isinstance(transition, RetryFailureTransition)
    assert transition.attempt.retry_count == 1
    assert transition.attempt.failure == "CYCLE_TIMEOUT"


async def test_retry_save_ack_timeout은_원래_failure와_count를_재생합니다() -> None:
    repository = RecordingRepository(fail_on="retry")
    classifier = _ScriptedClassifier([LiveRetryableError("model")])

    await _service(
        classifier=classifier,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert isinstance(transition, RetryFailureTransition)
    assert transition.attempt.failure == "LiveRetryableError"
    assert transition.attempt.retry_count == 1


async def test_PREPARED_ack_timeout은_retry로_후퇴하지_않습니다() -> None:
    repository = RecordingRepository(fail_on="prepared")
    runs = _ScriptedRuns(snapshots=[_snapshot()])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    assert isinstance(repository.reconciliations[0], PreparedTransition)
    assert repository.attempts[NOTE].status is AttemptStatus.PREPARED
    assert runs.apply_calls == []


async def test_terminal_ack_timeout은_exact_terminal을_재생합니다() -> None:
    repository = RecordingRepository(fail_on="terminal")
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[ApplyResult(ApplyStatus.APPLIED)],
    )

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert isinstance(transition, TerminalTransition)
    assert transition.status is AttemptStatus.PROCESSED
    assert repository.attempts == {}


async def test_REJECTED_OUTPUT_terminal_ack_timeout은_고정_reason을_재생합니다() -> None:
    repository = RecordingRepository(fail_on="terminal")
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[ApplyResult(ApplyStatus.REJECTED_OUTPUT, "private model output")],
    )

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert isinstance(transition, TerminalTransition)
    assert transition.status is AttemptStatus.ABANDONED
    assert transition.failure == "REJECTED_OUTPUT"
    assert repository.attempts == {}


async def test_snapshot_boundary_ack_timeout은_classifier를_부르지_않습니다() -> None:
    repository = RecordingRepository(fail_on="boundary")
    snapshot = replace(_snapshot(), meeting_ended=True, boundary_sequence=1)
    runs = _ScriptedRuns(snapshots=[snapshot])
    classifier = _ScriptedClassifier([])

    await _service(
        runs=runs,
        classifier=classifier,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    assert repository.reconciliations == [BoundaryTransition(NOTE, 1)]
    assert classifier.calls == []


async def test_세_번째_own_timeout은_ABANDONED를_재생하고_네_번째_snapshot이_없습니다() -> None:
    repository = RecordingRepository()
    runs = _ScriptedRuns(snapshots=[OwnCancellation()] * 3)
    service = _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    )

    for _ in range(4):
        await service.tick()

    assert len(runs.snapshot_calls) == 3
    terminal = repository.reconciliations[-1]
    assert isinstance(terminal, TerminalTransition)
    assert terminal.status is AttemptStatus.ABANDONED
    assert terminal.failure == "CYCLE_TIMEOUT"


async def test_세_번째_failure_ABANDONED_ack_timeout은_same_terminal을_재생합니다() -> None:
    repository = RecordingRepository(fail_on="terminal")
    runs = _ScriptedRuns(snapshots=[_snapshot()] * 3)
    classifier = _ScriptedClassifier([LiveRetryableError("model")] * 3)
    service = _service(
        runs=runs,
        classifier=classifier,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
        clock=_Clock(NOW, NOW, NOW, NOW),
    )

    for _ in range(4):
        await service.tick()

    assert len(runs.snapshot_calls) == 3
    terminal = repository.reconciliations[-1]
    assert isinstance(terminal, TerminalTransition)
    assert terminal.status is AttemptStatus.ABANDONED
    assert terminal.failure == "LiveRetryableError"
