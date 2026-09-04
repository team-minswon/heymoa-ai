from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.dispatch import LiveProgress, PreparedAttempt
from heymoa.application.dto.live.transitions import (
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from tests.integration.live_context_reconciliation.conftest import RepositoryFixture
from tests.integration.live_context_reconciliation.support import (
    NOTE,
    RUN_2,
    attempt,
    retry,
)


async def test_retry_reconcile은_insert_exact_replay와_한_단계_증가만_허용합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    first = retry(retry_count=1, failure="첫 실패")
    second = retry(retry_count=2, failure="둘째 실패")

    await store.reconcile_timeout(RetryFailureTransition(first))
    await store.reconcile_timeout(RetryFailureTransition(first))
    await store.reconcile_timeout(RetryFailureTransition(second))

    assert await store.find_unresolved_attempt(NOTE) == second
    for invalid in (
        replace(second, retry_count=1, failure="역행"),
        replace(second, retry_count=4, failure="건너뜀"),
        replace(second, retry_count=2, failure="다른 실패"),
    ):
        with pytest.raises(ValueError):
            await store.reconcile_timeout(RetryFailureTransition(invalid))
    assert await store.find_unresolved_attempt(NOTE) == second


async def test_retry_reconcile은_다른_unresolved_run_key가_있으면_insert를_거부합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_retryable_failure(retry())

    with pytest.raises(ValueError):
        await store.reconcile_timeout(RetryFailureTransition(retry(run_key=RUN_2)))


async def test_retry_reconcile은_첫_count_2를_거부하고_ahead_state를_후퇴시키지_않습니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    with pytest.raises(ValueError):
        await store.reconcile_timeout(RetryFailureTransition(retry(retry_count=2)))

    prepared = attempt()
    await store.save_prepared(prepared)
    await store.reconcile_timeout(RetryFailureTransition(retry()))

    assert await store.find_unresolved_attempt(NOTE) == prepared


async def test_promotion_reconcile은_주기_기록을_같이_올립니다(
    repository: RepositoryFixture,
) -> None:
    """직접 승격이 마감에 잘려 재생될 때 기록만 NULL 로 남으면 그 주기는 되짚을 수 없습니다."""
    store, factory = repository
    saved_retry = retry(run_key=RUN_2)
    record: dict[str, JsonValue] = {"schema_version": 1, "error": "RuntimeError"}
    prepared = replace(
        saved_retry,
        payload=b"payload-2",
        status=AttemptStatus.PREPARED,
        failure=None,
        record=record,
    )
    await store.reconcile_timeout(RetryFailureTransition(saved_retry))
    await store.reconcile_timeout(PreparedTransition(prepared, promotion=True))

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT record FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(RUN_2)},
            )
        ).one()
    assert row == (record,)


async def test_prepared_reconcile은_direct와_promotion_ack_loss만_멱등적으로_재생합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    direct = attempt()
    await store.reconcile_timeout(PreparedTransition(direct, promotion=False))
    await store.reconcile_timeout(PreparedTransition(direct, promotion=False))
    await store.commit_terminal(
        direct, status=AttemptStatus.STALE, failure="stale", watermark_sequence=None
    )

    saved_retry = retry(run_key=RUN_2)
    prepared = replace(
        saved_retry,
        payload=b"payload-2",
        status=AttemptStatus.PREPARED,
        failure=None,
    )
    await store.reconcile_timeout(RetryFailureTransition(saved_retry))
    await store.reconcile_timeout(PreparedTransition(prepared, promotion=True))
    await store.reconcile_timeout(PreparedTransition(prepared, promotion=True))

    assert await store.find_unresolved_attempt(NOTE) == prepared


async def test_prepared_reconcile은_없는_retry의_promotion과_retry_row의_direct_insert를_거부합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    prepared = attempt()
    with pytest.raises(ValueError):
        await store.reconcile_timeout(PreparedTransition(prepared, promotion=True))

    await store.save_retryable_failure(retry())
    with pytest.raises(ValueError):
        await store.reconcile_timeout(PreparedTransition(prepared, promotion=False))


@pytest.mark.parametrize(
    "changed",
    [
        replace(attempt(), payload=b"changed"),
        replace(attempt(), retry_count=1),
    ],
)
async def test_prepared_reconcile은_payload_count_불일치를_거부합니다(
    repository: RepositoryFixture,
    changed: PreparedAttempt,
) -> None:
    store, _ = repository
    await store.reconcile_timeout(PreparedTransition(attempt(), promotion=False))

    with pytest.raises(ValueError):
        await store.reconcile_timeout(PreparedTransition(changed, promotion=False))


async def test_unknown과_terminal_reconcile은_ack_loss를_noop하고_상태를_후퇴시키지_않습니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    prepared = attempt()
    unknown = UnknownTransition(prepared, "apply 결과 미확정")
    terminal = TerminalTransition(
        replace(
            prepared,
            status=AttemptStatus.UNKNOWN_APPLY_RESULT,
            failure="apply 결과 미확정",
        ),
        AttemptStatus.PROCESSED,
        None,
        3,
    )
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(prepared)

    await store.reconcile_timeout(unknown)
    await store.reconcile_timeout(unknown)
    with pytest.raises(ValueError):
        await store.reconcile_timeout(UnknownTransition(prepared, "다른 UNKNOWN"))
    await store.reconcile_timeout(terminal)
    await store.reconcile_timeout(terminal)
    await store.reconcile_timeout(unknown)

    assert await store.find_unresolved_attempt(NOTE) is None
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 3, 3)
    with pytest.raises(ValueError):
        await store.reconcile_timeout(replace(terminal, status=AttemptStatus.ABANDONED))
    with pytest.raises(ValueError):
        await store.reconcile_timeout(replace(terminal, failure="다른 terminal"))


async def test_셋째_실패_ABANDONED_reconcile은_watermark를_한_번만_전진합니다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    first = retry(retry_count=1, failure="첫 실패")
    second = retry(retry_count=2, failure="둘째 실패")
    terminal = TerminalTransition(
        replace(second, retry_count=3),
        AttemptStatus.ABANDONED,
        "셋째 실패",
        3,
    )
    await store.save_boundary(NOTE, 3)
    await store.reconcile_timeout(RetryFailureTransition(first))
    await store.reconcile_timeout(RetryFailureTransition(second))

    await store.reconcile_timeout(terminal)
    await store.reconcile_timeout(terminal)

    async with factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT status, retry_count, failure FROM live_context_attempts "
                    "WHERE run_key = :run_key"
                ),
                {"run_key": str(first.run_key)},
            )
        ).one()
    assert row == (AttemptStatus.ABANDONED.value, 3, "셋째 실패")
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 3, 3)


async def test_terminal_reconcile은_attempt와_progress를_하나의_transaction으로_rollback합니다(
    rollback_probe: RepositoryFixture,
) -> None:
    store, _ = rollback_probe
    prepared = attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(prepared)

    with pytest.raises(DBAPIError):
        await store.reconcile_timeout(
            TerminalTransition(prepared, AttemptStatus.PROCESSED, None, 3)
        )

    assert await store.find_unresolved_attempt(NOTE) == prepared
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 3)
