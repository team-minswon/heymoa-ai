from dataclasses import replace

import pytest

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.transitions import (
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from tests.integration.live_context_reconciliation.conftest import RepositoryFixture
from tests.integration.live_context_reconciliation.support import NOTE, attempt, retry

INVALID_SHAPE = "sequence와 retry count"


@pytest.mark.parametrize(
    "invalid",
    [
        replace(attempt(), from_sequence=-1),
        replace(attempt(), from_sequence=4, to_sequence=3),
        replace(attempt(), retry_count=-1),
    ],
)
async def test_prepared_save는_DB에_내리기_전에_attempt_shape을_거부합니다(
    repository: RepositoryFixture,
    invalid: PreparedAttempt,
) -> None:
    store, _ = repository
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.save_prepared(invalid)
    assert await store.load_progress(NOTE) is None


async def test_retry_save는_음수_sequence를_DB에_내리기_전에_거부합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.save_retryable_failure(replace(retry(), from_sequence=-1))
    assert await store.load_progress(NOTE) is None


async def test_promote와_terminal_save는_스토어_조회보다_attempt_shape을_먼저_검증합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    saved_retry = retry()
    await store.save_retryable_failure(saved_retry)
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.promote_prepared(
            replace(
                attempt(retry_count=1),
                from_sequence=-1,
            )
        )

    await store.commit_terminal(
        saved_retry,
        status=AttemptStatus.STALE,
        failure="stale",
        watermark_sequence=None,
    )
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.commit_terminal(
            replace(saved_retry, retry_count=-1),
            status=AttemptStatus.STALE,
            failure="stale",
            watermark_sequence=None,
        )


async def test_reconcile_attempt_entry는_전이_판정보다_attempt_shape을_먼저_검증합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    invalid_retry = replace(retry(), from_sequence=-1)
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.reconcile_timeout(RetryFailureTransition(invalid_retry))

    invalid_prepared = replace(attempt(), from_sequence=-1)
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.reconcile_timeout(PreparedTransition(invalid_prepared, promotion=False))

    prepared = attempt()
    await store.save_prepared(prepared)
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.reconcile_timeout(
            UnknownTransition(replace(prepared, retry_count=-1), "unknown")
        )
    with pytest.raises(ValueError, match=INVALID_SHAPE):
        await store.reconcile_timeout(
            TerminalTransition(
                replace(prepared, from_sequence=-1),
                AttemptStatus.STALE,
                "stale",
                None,
            )
        )


async def test_direct_PREPARED는_retry_count_0만_허용하고_nonzero는_promotion만_허용합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    nonzero = attempt(retry_count=1)
    with pytest.raises(ValueError, match="direct PREPARED"):
        await store.save_prepared(nonzero)
    with pytest.raises(ValueError, match="direct PREPARED"):
        await store.reconcile_timeout(PreparedTransition(nonzero, promotion=False))

    saved_retry = retry()
    await store.save_retryable_failure(saved_retry)
    await store.reconcile_timeout(PreparedTransition(nonzero, promotion=True))
    assert await store.find_unresolved_attempt(NOTE) == nonzero
