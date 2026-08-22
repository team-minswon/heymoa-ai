"""실시간 Context repository의 DB 불변식을 한곳에서 검증합니다.

부분 index, row lock, transaction rollback이 같은 두 테이블과 test 전용 trigger를 공유하므로
파일을 나누지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.live_dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live_context import PgLiveProgressRepository

RepositoryFixture = tuple[PgLiveProgressRepository, async_sessionmaker[AsyncSession]]

NOTE = parse_tsid("01JAAAAAAAAAA")
OTHER_NOTE = parse_tsid("01JBBBBBBBBBB")
RUN_1 = parse_tsid("01JCCCCCCCCCC")
RUN_2 = parse_tsid("01JDDDDDDDDDD")


@pytest.fixture
async def repository(migrated: str) -> AsyncIterator[RepositoryFixture]:
    engine = create_engine(migrated)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
    factory = create_session_factory(engine)
    yield PgLiveProgressRepository(factory), factory
    await engine.dispose()


async def _install_rollback_probe(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session, session.begin():
        await session.execute(text("CREATE SEQUENCE live_context_attempt_flush_probe"))
        await session.execute(
            text(
                "CREATE FUNCTION probe_live_attempt_update() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "PERFORM nextval('live_context_attempt_flush_probe'); RETURN NEW; END $$"
            )
        )
        await session.execute(
            text(
                "CREATE TRIGGER probe_live_attempt_update BEFORE UPDATE "
                "ON live_context_attempts FOR EACH ROW EXECUTE FUNCTION probe_live_attempt_update()"
            )
        )
        await session.execute(
            text(
                "CREATE FUNCTION reject_live_progress_update() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "RAISE EXCEPTION 'progress update rejected'; END $$"
            )
        )
        await session.execute(
            text(
                "CREATE TRIGGER reject_live_progress_update BEFORE UPDATE "
                "ON live_context_progress FOR EACH ROW EXECUTE FUNCTION reject_live_progress_update()"
            )
        )


async def _remove_rollback_probe(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session, session.begin():
        await session.execute(
            text("DROP TRIGGER IF EXISTS probe_live_attempt_update ON live_context_attempts")
        )
        await session.execute(
            text("DROP TRIGGER IF EXISTS reject_live_progress_update ON live_context_progress")
        )
        await session.execute(text("DROP FUNCTION IF EXISTS probe_live_attempt_update()"))
        await session.execute(text("DROP FUNCTION IF EXISTS reject_live_progress_update()"))
        await session.execute(text("DROP SEQUENCE IF EXISTS live_context_attempt_flush_probe"))


@pytest.fixture
async def rollback_probe(repository: RepositoryFixture) -> AsyncIterator[RepositoryFixture]:
    _, factory = repository
    await _install_rollback_probe(factory)
    yield repository
    await _remove_rollback_probe(factory)


def _attempt(
    *,
    note_id: Tsid = NOTE,
    run_key: Tsid = RUN_1,
    from_sequence: int = 1,
    to_sequence: int = 3,
    payload: bytes = b'{"segments":[1,2,3]}',
) -> PreparedAttempt:
    return PreparedAttempt(
        run_key=run_key,
        note_id=note_id,
        from_sequence=from_sequence,
        to_sequence=to_sequence,
        snapshot_key="note:3",
        payload=payload,
        payload_hash="sha256:prepared",
        status=AttemptStatus.PREPARED,
        retry_count=0,
        failure=None,
    )


async def test_boundary_0을_저장하고_같은_값만_멱등적으로_허용한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository

    first = await store.save_boundary(NOTE, 0)
    second = await store.save_boundary(NOTE, 0)

    assert first == LiveProgress(NOTE, watermark_sequence=0, boundary_sequence=0)
    assert second == first
    with pytest.raises(ValueError):
        await store.save_boundary(NOTE, 1)
    assert await store.get(NOTE) == first


async def test_canonical_payload를_BYTEA로_한_byte도_바꾸지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    canonical = bytes(range(256))
    attempt = _attempt(payload=canonical)

    await store.save_prepared(attempt)

    assert await store.unresolved(NOTE) == attempt


@pytest.mark.parametrize(
    ("status", "blocks_second"),
    [
        (AttemptStatus.PREPARED, True),
        (AttemptStatus.RETRYABLE_FAILURE, True),
        (AttemptStatus.UNKNOWN_APPLY_RESULT, True),
        (AttemptStatus.BLOCKED_AUTH, True),
        (AttemptStatus.BLOCKED_CONTRACT, True),
        (AttemptStatus.STOPPED_NOT_FOUND, True),
        (AttemptStatus.STALE, False),
        (AttemptStatus.PROCESSED, False),
        (AttemptStatus.ABANDONED, False),
    ],
)
async def test_partial_unique가_unresolved만_note당_하나로_막는다(
    repository: RepositoryFixture,
    status: AttemptStatus,
    blocks_second: bool,
) -> None:
    store, _ = repository
    first = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(first)
    if status is not AttemptStatus.PREPARED:
        await store.commit_terminal(
            first,
            status=status,
            failure="상태별 predicate 확인",
            watermark_sequence=3,
        )

    second = _attempt(run_key=RUN_2)
    if blocks_second:
        with pytest.raises(IntegrityError):
            await store.save_prepared(second)
    else:
        await store.save_prepared(second)
        assert await store.unresolved(NOTE) == second


async def test_save_prepared는_PREPARED_status만_허용한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository

    with pytest.raises(ValueError):
        await store.save_prepared(replace(_attempt(), status=AttemptStatus.STALE))

    assert await store.get(NOTE) is None


@pytest.mark.parametrize("status", [AttemptStatus.PROCESSED, AttemptStatus.ABANDONED])
async def test_terminal_commit은_attempt와_watermark를_함께_반영한다(
    repository: RepositoryFixture,
    status: AttemptStatus,
) -> None:
    store, _ = repository
    attempt = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    await store.commit_terminal(
        attempt,
        status=status,
        failure=None,
        watermark_sequence=3,
    )

    assert await store.unresolved(NOTE) is None
    assert await store.get(NOTE) == LiveProgress(NOTE, 3, 3)


@pytest.mark.parametrize(
    ("terminal_status", "terminal_watermark"),
    [
        (AttemptStatus.STALE, None),
        (AttemptStatus.PROCESSED, 3),
        (AttemptStatus.ABANDONED, 3),
    ],
)
async def test_terminal_attempt를_unresolved_status로_다시_열지_않는다(
    repository: RepositoryFixture,
    terminal_status: AttemptStatus,
    terminal_watermark: int | None,
) -> None:
    store, _ = repository
    attempt = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)
    await store.commit_terminal(
        attempt,
        status=terminal_status,
        failure="terminal",
        watermark_sequence=terminal_watermark,
    )

    with pytest.raises(ValueError):
        await store.commit_terminal(
            attempt,
            status=AttemptStatus.UNKNOWN_APPLY_RESULT,
            failure="다시 열리면 안 됩니다",
            watermark_sequence=None,
        )

    assert await store.unresolved(NOTE) is None


async def test_row_lock_대기_뒤에도_terminal_attempt를_다시_열지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    attempt = _attempt()
    await store.save_prepared(attempt)

    async with factory() as terminal_writer, terminal_writer.begin():
        await terminal_writer.execute(
            text(
                "UPDATE live_context_attempts SET status = 'STALE', failure = '직렬화됨' "
                "WHERE run_key = :run_key"
            ),
            {"run_key": str(attempt.run_key)},
        )
        reopening = asyncio.create_task(
            store.commit_terminal(
                attempt,
                status=AttemptStatus.UNKNOWN_APPLY_RESULT,
                failure="다시 열리면 안 됩니다",
                watermark_sequence=None,
            )
        )
        await asyncio.sleep(0.05)
        assert not reopening.done(), "두 번째 transaction은 row lock을 기다려야 합니다"

    with pytest.raises(ValueError):
        await reopening
    assert await store.unresolved(NOTE) is None


async def test_같은_terminal_결과의_재호출은_후속_watermark를_되돌리지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    first = _attempt(to_sequence=3)
    second = _attempt(run_key=RUN_2, from_sequence=4, to_sequence=5)
    await store.save_boundary(NOTE, 5)
    await store.save_prepared(first)
    await store.commit_terminal(
        first,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )
    await store.save_prepared(second)
    await store.commit_terminal(
        second,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=5,
    )

    await store.commit_terminal(
        first,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )

    assert await store.get(NOTE) == LiveProgress(NOTE, 5, 5)


@pytest.mark.parametrize(
    ("status", "remains_unresolved"),
    [
        (AttemptStatus.UNKNOWN_APPLY_RESULT, True),
        (AttemptStatus.BLOCKED_AUTH, True),
        (AttemptStatus.BLOCKED_CONTRACT, True),
        (AttemptStatus.STOPPED_NOT_FOUND, True),
        (AttemptStatus.STALE, False),
    ],
)
async def test_stale과_blocked_unknown은_watermark를_전진시키지_않는다(
    repository: RepositoryFixture,
    status: AttemptStatus,
    remains_unresolved: bool,
) -> None:
    store, _ = repository
    attempt = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    await store.commit_terminal(
        attempt,
        status=status,
        failure="확인 필요",
        watermark_sequence=3,
    )

    assert await store.get(NOTE) == LiveProgress(NOTE, 0, 3)
    unresolved = await store.unresolved(NOTE)
    if remains_unresolved:
        assert unresolved == replace(attempt, status=status, failure="확인 필요")
    else:
        assert unresolved is None


async def test_watermark는_후퇴하거나_boundary를_넘을_수_없다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    first = _attempt(to_sequence=2)
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(first)
    await store.commit_terminal(
        first,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=2,
    )

    second = _attempt(run_key=RUN_2, from_sequence=3, to_sequence=3)
    await store.save_prepared(second)
    with pytest.raises(ValueError):
        await store.commit_terminal(
            second,
            status=AttemptStatus.PROCESSED,
            failure=None,
            watermark_sequence=1,
        )
    with pytest.raises(ValueError):
        await store.commit_terminal(
            second,
            status=AttemptStatus.PROCESSED,
            failure=None,
            watermark_sequence=4,
        )

    assert await store.get(NOTE) == LiveProgress(NOTE, 2, 3)
    assert await store.unresolved(NOTE) == second


@pytest.mark.parametrize("status", [AttemptStatus.PROCESSED, AttemptStatus.ABANDONED])
async def test_watermark는_저장된_attempt의_to_sequence와_같아야_한다(
    repository: RepositoryFixture,
    status: AttemptStatus,
) -> None:
    store, _ = repository
    attempt = _attempt(from_sequence=1, to_sequence=3)
    await store.save_boundary(NOTE, 10)
    await store.save_prepared(attempt)

    with pytest.raises(ValueError):
        await store.commit_terminal(
            attempt,
            status=status,
            failure=None,
            watermark_sequence=10,
        )

    assert await store.get(NOTE) == LiveProgress(NOTE, 0, 10)
    assert await store.unresolved(NOTE) == attempt


async def test_attempt_SQL_flush_뒤_progress_DB_실패가_transaction을_전부_rollback한다(
    rollback_probe: RepositoryFixture,
) -> None:
    store, factory = rollback_probe
    attempt = _attempt(to_sequence=3)
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    with pytest.raises(DBAPIError):
        await store.commit_terminal(
            attempt,
            status=AttemptStatus.PROCESSED,
            failure="rollback 대상",
            watermark_sequence=3,
        )

    async with factory() as session:
        probe = (
            await session.execute(
                text("SELECT last_value, is_called FROM live_context_attempt_flush_probe")
            )
        ).one()
        stored = (
            await session.execute(
                text("SELECT status, failure FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(attempt.run_key)},
            )
        ).one()
    assert probe == (1, True), "attempt UPDATE SQL이 progress 실패보다 먼저 실행돼야 합니다"
    assert stored == (AttemptStatus.PREPARED.value, None)
    assert await store.get(NOTE) == LiveProgress(NOTE, 0, 3)
    assert await store.unresolved(NOTE) == attempt


async def test_terminal_update가_run_key와_payload_hash를_바꾸지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    attempt = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    changed = replace(attempt, payload=b"changed", payload_hash="sha256:changed")
    await store.commit_terminal(
        changed,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )

    async with factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT run_key, payload, payload_hash FROM live_context_attempts "
                    "WHERE run_key = :run_key"
                ),
                {"run_key": str(RUN_1)},
            )
        ).one()
    assert row == (str(RUN_1), attempt.payload, attempt.payload_hash)


async def test_없는_note의_진행은_None이다(repository: RepositoryFixture) -> None:
    store, _ = repository

    assert await store.get(OTHER_NOTE) is None
