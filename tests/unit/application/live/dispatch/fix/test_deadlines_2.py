from dataclasses import replace

import anyio
from tests.unit.application.live.dispatch.data import NOTE, _attempt, _Deadlines, _snapshot
from tests.unit.application.live.dispatch.fakes import _ScriptedRuns, _service
from tests.unit.application.live.dispatch.fix.deadline_helpers import (
    CheckpointReconciliationRepository,
    CycleDeadlines,
    HangingReconciliationRepository,
    OwnCancellation,
    RecordingRepository,
)

from heymoa.application.dto.live.transitions import LaneBlockTransition, UnknownTransition
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveUnknownApplyResultError,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus


async def test_apply_own_timeout은_UNKNOWN_CYCLE_TIMEOUT을_재생합니다() -> None:
    repository = RecordingRepository()
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[OwnCancellation()])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert isinstance(transition, UnknownTransition)
    assert transition.failure == "CYCLE_TIMEOUT"
    assert repository.attempts[NOTE].status is AttemptStatus.UNKNOWN_APPLY_RESULT


async def test_recovery_GET_own_timeout은_durable_mutation이_없습니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = RecordingRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[OwnCancellation()])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    # **재전송 횟수는 예외입니다.** 나가기 전에 세지 않으면 호출 중 종료가 상한을
    # 우회합니다 — 세는 것 자체가 durable 이어야 합니다.
    assert repository.reconciliations == []
    assert repository.attempts[NOTE] == replace(attempt, republish_count=1)


async def test_apply_error_UNKNOWN_ack_timeout은_원래_failure를_재생합니다() -> None:
    repository = RecordingRepository(fail_on="unknown")
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[LiveUnknownApplyResultError("ambiguous")],
    )

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert isinstance(transition, UnknownTransition)
    assert transition.failure == "LiveUnknownApplyResultError"


async def test_lane_ack_timeout은_exact_block을_재생합니다() -> None:
    repository = RecordingRepository(fail_on="lane")
    runs = _ScriptedRuns(snapshots=[LiveAuthError("auth")])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert transition == LaneBlockTransition(NOTE, LaneStatus.BLOCKED_AUTH, "LiveAuthError")


async def test_inner_TimeoutError는_own_deadline_reconciliation을_시작하지_않습니다() -> None:
    repository = RecordingRepository()
    runs = _ScriptedRuns(snapshots=[TimeoutError("inner")])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    assert repository.reconciliations == []
    assert repository.attempts == {}


async def test_recovery_404_PUT_own_timeout은_UNKNOWN을_재생합니다() -> None:
    attempt = _attempt(AttemptStatus.PREPARED)
    repository = RecordingRepository(attempts={NOTE: attempt})
    runs = _ScriptedRuns(recoveries=[None], applies=[OwnCancellation()])

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
        reconcile_deadlines=_Deadlines(),
    ).tick()

    transition = repository.reconciliations[0]
    assert transition == UnknownTransition(replace(attempt, republish_count=1), "CYCLE_TIMEOUT")
    assert repository.attempts[NOTE].status is AttemptStatus.UNKNOWN_APPLY_RESULT


async def test_reconciliation_hang은_1초_안에_끝나고_외부호출을_추가하지_않습니다() -> None:
    repository = HangingReconciliationRepository()
    runs = _ScriptedRuns(snapshots=[OwnCancellation()])
    started = anyio.current_time()

    await _service(
        runs=runs,
        repository=repository,
        deadlines=CycleDeadlines(),
    ).tick()

    assert anyio.current_time() - started < 1.5
    assert len(runs.snapshot_calls) == 1
    assert runs.apply_calls == []


async def test_reconciliation_이후_checkpoint가_외부_cancellation을_재전파합니다() -> None:
    repository = CheckpointReconciliationRepository()
    runs = _ScriptedRuns(snapshots=[OwnCancellation()])
    returned = False

    async def run() -> None:
        nonlocal returned
        await _service(
            runs=runs,
            repository=repository,
            deadlines=CycleDeadlines(),
        ).tick()
        returned = True

    async with anyio.create_task_group() as group:
        group.start_soon(run)
        await repository.entered.wait()
        group.cancel_scope.cancel()
        repository.release.set()

    assert repository.completed
    assert not returned
