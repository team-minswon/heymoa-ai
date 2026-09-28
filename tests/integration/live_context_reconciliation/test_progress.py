import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.live.transitions import BoundaryTransition, LaneBlockTransition
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from tests.integration.live_context_reconciliation.conftest import RepositoryFixture
from tests.integration.live_context_reconciliation.support import (
    NOTE,
    OTHER_NOTE,
    RUN_2,
    attempt,
    retry,
)

ENDED_NOTE = parse_tsid("01JEEEEEEEEEE")


async def test_pending_note_ids는_ACTIVE이면서_회수할_note만_정렬합니다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    note_ids = tuple(
        parse_tsid(value)
        for value in (
            "01J0000000001",
            "01J0000000002",
            "01J0000000003",
            "01J0000000004",
            "01J0000000005",
            "01J0000000006",
        )
    )
    async with factory() as session, session.begin():
        await session.execute(
            text(
                "INSERT INTO live_context_progress "
                "(note_id, watermark_sequence, boundary_sequence, lane_status, lane_failure) "
                "VALUES (:open, 0, NULL, 'ACTIVE', NULL), (:incomplete, 2, 3, 'ACTIVE', NULL), "
                "(:complete, 3, 3, 'ACTIVE', NULL), "
                "(:blocked, 0, NULL, 'BLOCKED_AUTH', '차단'), "
                "(:stopped, 0, NULL, 'STOPPED_NOT_FOUND', '종료'), "
                "(:unresolved, 3, 3, 'ACTIVE', NULL)"
            ),
            dict(
                zip(
                    ("open", "incomplete", "complete", "blocked", "stopped", "unresolved"),
                    map(str, note_ids),
                    strict=True,
                )
            ),
        )
        await session.execute(
            text(
                "INSERT INTO live_context_attempts "
                "(run_key, note_id, from_sequence, to_sequence, snapshot_key, status, "
                "retry_count, payload, payload_hash, failure) VALUES "
                "('01J0000000007', :note_id, 1, 3, 'snapshot', 'PREPARED', "
                "0, 'payload', 'hash', NULL)"
            ),
            {"note_id": str(note_ids[5])},
        )

    assert await store.pending_note_ids() == (note_ids[0], note_ids[1], note_ids[5])


async def test_boundary_reconcile은_삽성과_멱등성을_지키고_lane과_attempt를_보존합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.reconcile_timeout(BoundaryTransition(NOTE, 0))
    await store.reconcile_timeout(BoundaryTransition(NOTE, 0))
    saved_retry = retry()
    await store.save_retryable_failure(saved_retry)
    await store.block_lane(NOTE, status=LaneStatus.BLOCKED_AUTH, failure="인증 실패")

    await store.reconcile_timeout(BoundaryTransition(NOTE, 0))

    assert await store.load_progress(NOTE) == LiveProgress(
        NOTE, 0, 0, LaneStatus.BLOCKED_AUTH, "인증 실패"
    )
    assert await store.find_unresolved_attempt(NOTE) == saved_retry


async def test_boundary_reconcile은_null을_저장하고_DB_실패시_progress와_attempt를_rollback합니다(
    rollback_probe: RepositoryFixture,
) -> None:
    store, _ = rollback_probe
    saved_retry = retry()
    await store.save_retryable_failure(saved_retry)

    with pytest.raises(DBAPIError):
        await store.reconcile_timeout(BoundaryTransition(NOTE, 3))

    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, None)
    assert await store.find_unresolved_attempt(NOTE) == saved_retry


async def test_boundary_reconcile은_다른_경계와_watermark보다_작은_경계를_거부합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_boundary(NOTE, 3)
    with pytest.raises(ValueError):
        await store.reconcile_timeout(BoundaryTransition(NOTE, 4))

    prepared = attempt(note_id=OTHER_NOTE, run_key=RUN_2)
    await store.save_prepared(prepared)
    await store.commit_terminal(
        prepared,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )
    with pytest.raises(ValueError):
        await store.reconcile_timeout(BoundaryTransition(OTHER_NOTE, 2))

    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 3)
    assert await store.load_progress(OTHER_NOTE) == LiveProgress(OTHER_NOTE, 3, None)


async def test_lane_block_reconcile은_progress와_attempt를_보존하고_다른_차단을_거부합니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    prepared = attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(prepared)
    intent = LaneBlockTransition(NOTE, LaneStatus.BLOCKED_CONTRACT, "계약 불일치")

    await store.reconcile_timeout(intent)
    await store.reconcile_timeout(intent)

    assert await store.load_progress(NOTE) == LiveProgress(
        NOTE, 0, 3, LaneStatus.BLOCKED_CONTRACT, "계약 불일치"
    )
    assert await store.find_unresolved_attempt(NOTE) == prepared
    with pytest.raises(ValueError):
        await store.reconcile_timeout(
            LaneBlockTransition(NOTE, LaneStatus.BLOCKED_AUTH, "인증 실패")
        )


async def test_state는_진행과_미해결_attempt를_한_번에_읽습니다(
    repository: RepositoryFixture,
) -> None:
    """**따로 읽으면 활성 회의 수만큼 왕복이 두 배가 됩니다.**

    1초마다 도는 폴링이라 그 배수가 그대로 부하입니다.
    """
    store, factory = repository
    prepared = attempt()
    await store.save_prepared(prepared)
    queries: list[str] = []

    @event.listens_for(factory.kw["bind"].sync_engine, "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany) -> None:  # type: ignore[no-untyped-def]
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    state = await store.load_state(prepared.note_id)

    assert (state.progress is not None, state.attempt, len(queries)) == (True, prepared, 1)


async def test_states는_여러_note를_한_번에_읽고_진행이_없는_note는_뺍니다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    prepared = attempt()
    await store.save_prepared(prepared)
    await store.save_boundary(ENDED_NOTE, 0)
    queries: list[str] = []

    @event.listens_for(factory.kw["bind"].sync_engine, "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany) -> None:  # type: ignore[no-untyped-def]
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    states = await store.load_states([prepared.note_id, ENDED_NOTE, OTHER_NOTE])

    assert (
        sorted(states, key=str),
        states[prepared.note_id].attempt,
        states[ENDED_NOTE].attempt,
        len(queries),
    ) == (sorted([prepared.note_id, ENDED_NOTE], key=str), prepared, None, 1)


async def test_state는_없는_note에_둘_다_없음을_돌려줍니다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository

    state = await store.load_state(OTHER_NOTE)

    assert (state.progress, state.attempt) == (None, None)
