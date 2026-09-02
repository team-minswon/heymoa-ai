from dataclasses import replace

import pytest

from heymoa.application.dto.live.dispatch import LiveProgress, PreparedAttempt
from heymoa.application.dto.live.transitions import (
    BoundaryTransition,
    RetryFailureTransition,
    TerminalTransition,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from tests.doubles.live_context import FakeLiveProgressRepository

NOTE = parse_tsid("01JAAAAAAAAAA")
RUN = parse_tsid("01JBBBBBBBBBB")


def _retry(count: int = 1, failure: str = "일시 실패") -> PreparedAttempt:
    return PreparedAttempt(
        RUN,
        NOTE,
        1,
        3,
        None,
        None,
        None,
        AttemptStatus.RETRYABLE_FAILURE,
        count,
        failure,
    )


def _prepared(*, note_id: Tsid = NOTE, run_key: Tsid = RUN) -> PreparedAttempt:
    return PreparedAttempt(
        run_key,
        note_id,
        1,
        3,
        "snapshot",
        b"payload",
        "hash",
        AttemptStatus.PREPARED,
        0,
        None,
    )


@pytest.mark.parametrize(
    "progress",
    [
        LiveProgress(NOTE, -1, None),
        LiveProgress(NOTE, 4, 3),
        LiveProgress(NOTE, 0, -1),
        LiveProgress(NOTE, 0, None, LaneStatus.ACTIVE, "실패"),
        LiveProgress(NOTE, 0, None, LaneStatus.BLOCKED_AUTH, None),
    ],
)
def test_progress_fake는_production이_거부할_fixture를_즉시_거부합니다(
    progress: LiveProgress,
) -> None:
    with pytest.raises(ValueError):
        FakeLiveProgressRepository(progress={NOTE: progress})


@pytest.mark.parametrize(
    "attempt",
    [
        replace(_prepared(), payload=None),
        replace(_prepared(), retry_count=-1),
        replace(_prepared(), status=AttemptStatus.PROCESSED),
        replace(_prepared(), from_sequence=4),
    ],
)
def test_progress_fake는_production이_거부할_attempt_fixture를_거부합니다(
    attempt: PreparedAttempt,
) -> None:
    with pytest.raises(ValueError):
        FakeLiveProgressRepository(attempts={NOTE: attempt})


def test_progress_fake는_중복_run_key_fixture를_거부합니다() -> None:
    other_note = parse_tsid("01JCCCCCCCCCC")
    with pytest.raises(ValueError):
        FakeLiveProgressRepository(
            attempts={NOTE: _prepared(), other_note: _prepared(note_id=other_note)}
        )


async def test_progress_fake는_다른_note에_중복_run_key를_저장하지_않습니다() -> None:
    other_note = parse_tsid("01JCCCCCCCCCC")
    repository = FakeLiveProgressRepository(attempts={NOTE: _prepared()})

    with pytest.raises(ValueError):
        await repository.save_prepared(_prepared(note_id=other_note))


async def test_progress_fake는_pending_선택과_retry_replay를_DB와_같게_처리합니다() -> None:
    complete = parse_tsid("01JCCCCCCCCCC")
    blocked = parse_tsid("01JDDDDDDDDDD")
    repository = FakeLiveProgressRepository(
        progress={
            NOTE: LiveProgress(NOTE, 0, None),
            complete: LiveProgress(complete, 3, 3),
            blocked: LiveProgress(blocked, 0, None, LaneStatus.BLOCKED_CONTRACT, "계약 불일치"),
        }
    )

    await repository.reconcile_timeout(RetryFailureTransition(_retry()))
    await repository.reconcile_timeout(RetryFailureTransition(_retry()))
    await repository.reconcile_timeout(RetryFailureTransition(_retry(2, "둘째 실패")))

    assert await repository.pending_note_ids() == (NOTE,)
    assert await repository.find_unresolved_attempt(NOTE) == _retry(2, "둘째 실패")


async def test_progress_fake는_boundary를_넘는_terminal을_원자적으로_거부합니다() -> None:
    repository = FakeLiveProgressRepository()
    await repository.reconcile_timeout(BoundaryTransition(NOTE, 2))
    retry = _retry(2, "둘째 실패")
    await repository.reconcile_timeout(RetryFailureTransition(_retry()))
    await repository.reconcile_timeout(RetryFailureTransition(retry))
    intent = TerminalTransition(
        replace(retry, retry_count=3),
        AttemptStatus.ABANDONED,
        "셋째 실패",
        3,
    )

    with pytest.raises(ValueError):
        await repository.reconcile_timeout(intent)

    assert await repository.find_unresolved_attempt(NOTE) == retry
    assert await repository.load_progress(NOTE) == LiveProgress(NOTE, 0, 2)
