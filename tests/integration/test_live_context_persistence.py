from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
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


async def test_note마다_unresolved_attempt는_DB가_하나만_허용한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_prepared(_attempt())

    with pytest.raises(IntegrityError):
        await store.save_prepared(_attempt(run_key=RUN_2))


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


async def test_terminal_transaction이_실패하면_attempt와_watermark를_모두_rollback한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    attempt = _attempt(to_sequence=4)
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    with pytest.raises(ValueError):
        await store.commit_terminal(
            attempt,
            status=AttemptStatus.PROCESSED,
            failure="반영되면 안 됩니다",
            watermark_sequence=4,
        )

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
