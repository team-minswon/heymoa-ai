from dataclasses import replace

import pytest

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.transitions import (
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from tests.doubles.live_context import FakeLiveProgressRepository

INVALID_SHAPE = "sequence와 retry count"
NOTE = parse_tsid("01JAAAAAAAAAA")
RUN = parse_tsid("01JBBBBBBBBBB")


def _prepared() -> PreparedAttempt:
    return PreparedAttempt(
        RUN,
        NOTE,
        1,
        3,
        "snapshot",
        b"payload",
        "hash",
        AttemptStatus.PREPARED,
        0,
        None,
    )


def _retry() -> PreparedAttempt:
    return PreparedAttempt(
        RUN,
        NOTE,
        1,
        3,
        None,
        None,
        None,
        AttemptStatus.RETRYABLE_FAILURE,
        1,
        "일시 실패",
    )


async def test_fake_runtime_save는_attempt_shape을_모든_저장_진입점에서_검증합니다() -> None:
    repository = FakeLiveProgressRepository()
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.save_prepared(replace(_prepared(), from_sequence=-1))
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.save_retryable_failure(replace(_retry(), from_sequence=-1))

    saved_retry = _retry()
    await repository.save_retryable_failure(saved_retry)
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.promote_prepared(replace(_prepared(), from_sequence=-1, retry_count=1))

    await repository.commit_terminal(
        saved_retry,
        status=AttemptStatus.STALE,
        failure="stale",
        watermark_sequence=None,
    )
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.commit_terminal(
            replace(saved_retry, retry_count=-1),
            status=AttemptStatus.STALE,
            failure="stale",
            watermark_sequence=None,
        )


async def test_fake_reconcile은_attempt_shape을_모든_attempt_전이_진입점에서_검증합니다() -> None:
    repository = FakeLiveProgressRepository()
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.reconcile_timeout(
            RetryFailureTransition(replace(_retry(), from_sequence=-1))
        )
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.reconcile_timeout(
            PreparedTransition(replace(_prepared(), from_sequence=-1), promotion=False)
        )

    prepared = _prepared()
    await repository.save_prepared(prepared)
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.reconcile_timeout(
            UnknownTransition(replace(prepared, retry_count=-1), "unknown")
        )
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await repository.reconcile_timeout(
            TerminalTransition(
                replace(prepared, from_sequence=-1),
                AttemptStatus.STALE,
                "stale",
                None,
            )
        )


async def test_fake_direct_PREPARED는_retry_count_0만_받고_nonzero는_promotion만_받습니다() -> None:
    repository = FakeLiveProgressRepository()
    nonzero = replace(_prepared(), retry_count=1)
    with pytest.raises(ValueError, match="direct PREPARED"):
        await repository.save_prepared(nonzero)
    with pytest.raises(ValueError, match="direct PREPARED"):
        await repository.reconcile_timeout(PreparedTransition(nonzero, promotion=False))

    await repository.save_retryable_failure(_retry())
    await repository.reconcile_timeout(PreparedTransition(nonzero, promotion=True))
    assert await repository.find_unresolved_attempt(NOTE) == nonzero


async def test_terminal_attempt는_재전송을_못_셉니다() -> None:
    """**payload 가 남은 terminal 원장도 trio 만 보면 통과합니다.**

    끝난 run 의 횟수를 올리면 그 뒤 판정이 전부 어긋납니다 — 상태까지 봐야 합니다.
    """
    repository = FakeLiveProgressRepository()
    terminal = replace(_prepared(), status=AttemptStatus.PROCESSED)

    with pytest.raises(ValueError, match="미해결"):
        await repository.count_republish(terminal)
