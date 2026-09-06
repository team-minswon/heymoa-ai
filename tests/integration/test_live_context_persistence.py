"""실시간 Context repository의 DB 불변식을 한곳에서 검증합니다.

부분 index, row lock, transaction rollback이 같은 두 테이블과 test 전용 trigger를 공유하므로
파일을 나누지 않습니다.
"""

import asyncio
import hashlib
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from tests.factories.policies import POOL

RepositoryFixture = tuple[PgLiveProgressRepository, async_sessionmaker[AsyncSession]]

NOTE = parse_tsid("01JAAAAAAAAAA")
OTHER_NOTE = parse_tsid("01JBBBBBBBBBB")
RUN_1 = parse_tsid("01JCCCCCCCCCC")
RUN_2 = parse_tsid("01JDDDDDDDDDD")


@pytest.fixture
async def repository(migrated: str) -> AsyncIterator[RepositoryFixture]:
    engine = create_engine(migrated, POOL)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
    factory = create_session_factory(engine)
    yield PgLiveProgressRepository(factory), factory
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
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
    payload: bytes | None = b'{"segments":[1,2,3]}',
    status: AttemptStatus = AttemptStatus.PREPARED,
    retry_count: int = 0,
    failure: str | None = None,
) -> PreparedAttempt:
    return PreparedAttempt(
        run_key=run_key,
        note_id=note_id,
        from_sequence=from_sequence,
        to_sequence=to_sequence,
        payload=payload,
        status=status,
        retry_count=retry_count,
        failure=failure,
    )


def _retry(*, retry_count: int = 1, failure: str = "일시 실패") -> PreparedAttempt:
    return _attempt(
        payload=None,
        status=AttemptStatus.RETRYABLE_FAILURE,
        retry_count=retry_count,
        failure=failure,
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
    assert await store.load_progress(NOTE) == first


async def test_canonical_payload를_BYTEA로_한_byte도_바꾸지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    canonical = bytes(range(256))
    attempt = _attempt(payload=canonical)

    await store.save_prepared(attempt)

    assert await store.find_unresolved_attempt(NOTE) == attempt


@pytest.mark.parametrize(
    "status",
    [LaneStatus.BLOCKED_AUTH, LaneStatus.BLOCKED_CONTRACT, LaneStatus.STOPPED_NOT_FOUND],
)
async def test_lane_block과_resume은_watermark_boundary_attempt를_보존한다(
    repository: RepositoryFixture,
    status: LaneStatus,
) -> None:
    store, _ = repository
    attempt = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    blocked = await store.block_lane(NOTE, status=status, failure="lane 차단")
    assert blocked == LiveProgress(NOTE, 0, 3, status, "lane 차단")
    assert await store.find_unresolved_attempt(NOTE) == attempt

    resumed = await store.resume_lane(NOTE)
    assert resumed == LiveProgress(NOTE, 0, 3, LaneStatus.ACTIVE, None)
    assert await store.find_unresolved_attempt(NOTE) == attempt


async def test_retryable_failure는_같은_row의_count와_failure를_누적한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    first = _retry(retry_count=1, failure="첫 실패")
    second = _retry(retry_count=2, failure="두 번째 실패")

    await store.save_retryable_failure(first)
    await store.save_retryable_failure(second)

    assert await store.find_unresolved_attempt(NOTE) == second


async def test_retry_count_2는_세번째_실패에서_ABANDONED_count_3으로_닫힌다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    retry = _retry(retry_count=2, failure="두 번째 실패")
    await store.save_boundary(NOTE, 3)
    await store.save_retryable_failure(retry)

    await store.commit_terminal(
        replace(retry, retry_count=3),
        status=AttemptStatus.ABANDONED,
        failure="세 번째 실패",
        watermark_sequence=3,
    )

    async with factory() as session:
        stored = (
            await session.execute(
                text(
                    "SELECT status, retry_count, failure FROM live_context_attempts "
                    "WHERE run_key = :run_key"
                ),
                {"run_key": str(retry.run_key)},
            )
        ).one()
    assert stored == (AttemptStatus.ABANDONED.value, 3, "세 번째 실패")
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 3, 3)


async def test_row_lock_뒤_stale_retry_count로_ABANDONED를_commit하지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    stale = _retry(retry_count=1, failure="첫 실패")
    await store.save_boundary(NOTE, 3)
    await store.save_retryable_failure(stale)

    async with factory() as newer_writer, newer_writer.begin():
        await newer_writer.execute(
            text(
                "UPDATE live_context_attempts SET retry_count = 2, failure = '두 번째 실패' "
                "WHERE run_key = :run_key"
            ),
            {"run_key": str(stale.run_key)},
        )
        closing = asyncio.create_task(
            store.commit_terminal(
                stale,
                status=AttemptStatus.ABANDONED,
                failure="stale 세 번째 실패",
                watermark_sequence=3,
            )
        )
        await asyncio.sleep(0.05)
        assert not closing.done(), "terminal writer는 최신 retry count의 row lock을 기다려야 합니다"

    with pytest.raises(ValueError):
        await closing
    assert await store.find_unresolved_attempt(NOTE) == replace(
        stale, retry_count=2, failure="두 번째 실패"
    )
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 3)


async def test_retry_count를_건너뛰어_ABANDONED로_닫지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    current = _retry(retry_count=2, failure="두 번째 실패")
    await store.save_boundary(NOTE, 3)
    await store.save_retryable_failure(current)

    with pytest.raises(ValueError):
        await store.commit_terminal(
            replace(current, retry_count=4),
            status=AttemptStatus.ABANDONED,
            failure="count 건너뜀",
            watermark_sequence=3,
        )

    assert await store.find_unresolved_attempt(NOTE) == current
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 3)


async def test_retry에서_STALE로_닫을_때_DB의_retry_count를_보존한다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    current = _retry(retry_count=2, failure="두 번째 실패")
    await store.save_retryable_failure(current)

    await store.commit_terminal(
        replace(current, retry_count=1),
        status=AttemptStatus.STALE,
        failure="snapshot 409",
        watermark_sequence=None,
    )

    async with factory() as session:
        stored = (
            await session.execute(
                text(
                    "SELECT status, retry_count, failure FROM live_context_attempts "
                    "WHERE run_key = :run_key"
                ),
                {"run_key": str(current.run_key)},
            )
        ).one()
    assert stored == (AttemptStatus.STALE.value, 2, "snapshot 409")


@pytest.mark.parametrize("mark_unknown", [False, True])
async def test_payload_이후_terminal과_멱등_replay는_DB의_retry_count를_보존한다(
    repository: RepositoryFixture,
    mark_unknown: bool,
) -> None:
    store, factory = repository
    retry = _retry(retry_count=2, failure="두 번째 실패")
    prepared = replace(
        retry,
        payload=b"payload",
        status=AttemptStatus.PREPARED,
        failure=None,
    )
    await store.save_boundary(NOTE, 3)
    await store.save_retryable_failure(retry)
    await store.promote_prepared(prepared)
    stale_caller = replace(prepared, retry_count=0)
    if mark_unknown:
        await store.commit_terminal(
            stale_caller,
            status=AttemptStatus.UNKNOWN_APPLY_RESULT,
            failure="apply 결과 미확정",
            watermark_sequence=None,
        )

    await store.commit_terminal(
        stale_caller,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )
    await store.commit_terminal(
        stale_caller,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )

    async with factory() as session:
        retry_count = await session.scalar(
            text("SELECT retry_count FROM live_context_attempts WHERE run_key = :run_key"),
            {"run_key": str(prepared.run_key)},
        )
    assert retry_count == 2


@pytest.mark.parametrize(
    "changed",
    [
        _retry(retry_count=0, failure="count 후퇴"),
        _retry(retry_count=3, failure="count 건너뜀"),
        replace(_retry(retry_count=2), to_sequence=4),
    ],
)
async def test_retryable_failure는_count_후퇴와_건너뛰기와_range_변경을_거부한다(
    repository: RepositoryFixture,
    changed: PreparedAttempt,
) -> None:
    store, _ = repository
    original = _retry(retry_count=1, failure="첫 실패")
    await store.save_retryable_failure(original)

    with pytest.raises(ValueError):
        await store.save_retryable_failure(changed)

    assert await store.find_unresolved_attempt(NOTE) == original


async def test_retryable_failure는_같은_row를_PREPARED로_승격한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    retry = _retry()
    prepared = replace(
        retry,
        payload=bytes(range(256)),
        status=AttemptStatus.PREPARED,
        failure=None,
    )
    await store.save_retryable_failure(retry)

    await store.promote_prepared(prepared)

    assert await store.find_unresolved_attempt(NOTE) == prepared


@pytest.mark.parametrize(
    ("status", "watermark", "stored_count", "caller_count"),
    [
        (AttemptStatus.ABANDONED, 3, 2, 3),
        (AttemptStatus.STALE, None, 3, 3),
    ],
)
async def test_payload전_retry는_NULL_payload_terminal로_닫힌다(
    repository: RepositoryFixture,
    status: AttemptStatus,
    watermark: int | None,
    stored_count: int,
    caller_count: int,
) -> None:
    store, factory = repository
    retry = _retry(retry_count=stored_count)
    await store.save_boundary(NOTE, 3)
    await store.save_retryable_failure(retry)

    await store.commit_terminal(
        replace(retry, retry_count=caller_count),
        status=status,
        failure="terminal",
        watermark_sequence=watermark,
    )

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT status, payload FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(retry.run_key)},
            )
        ).one()
    assert row == (status.value, None)
    assert await store.find_unresolved_attempt(NOTE) is None
    progress = await store.load_progress(NOTE)
    assert progress is not None
    assert progress.watermark_sequence == (3 if watermark is not None else 0)


@pytest.mark.parametrize(
    ("status", "payload", "retry_count", "failure"),
    [
        ("PREPARED", None, 0, None),
        ("UNKNOWN_APPLY_RESULT", None, 0, None),
        ("PROCESSED", None, 0, None),
        ("RETRYABLE_FAILURE", b"payload", 1, "실패"),
    ],
)
async def test_attempt_payload_CHECK가_상태별_잘못된_NULL_조합을_거부한다(
    repository: RepositoryFixture,
    status: str,
    payload: bytes | None,
    retry_count: int,
    failure: str | None,
) -> None:
    _, factory = repository
    async with factory() as session:
        with pytest.raises(IntegrityError):
            async with session.begin():
                await session.execute(
                    text("INSERT INTO live_context_progress (note_id) VALUES (:note_id)"),
                    {"note_id": str(NOTE)},
                )
                await session.execute(
                    text(
                        "INSERT INTO live_context_attempts "
                        "(run_key, note_id, from_sequence, to_sequence, status, "
                        "retry_count, payload, failure) VALUES "
                        "(:run_key, :note_id, 1, 3, :status, :retry_count, :payload, :failure)"
                    ),
                    {
                        "run_key": str(RUN_1),
                        "note_id": str(NOTE),
                        "status": status,
                        "retry_count": retry_count,
                        "payload": payload,
                        "failure": failure,
                    },
                )


@pytest.mark.parametrize(
    ("status", "failure"),
    [("ACTIVE", "남으면 안 됩니다"), ("BLOCKED_AUTH", None)],
)
async def test_lane_CHECK가_status와_failure의_잘못된_조합을_거부한다(
    repository: RepositoryFixture,
    status: str,
    failure: str | None,
) -> None:
    _, factory = repository
    async with factory() as session:
        with pytest.raises(IntegrityError):
            async with session.begin():
                await session.execute(
                    text(
                        "INSERT INTO live_context_progress "
                        "(note_id, lane_status, lane_failure) "
                        "VALUES (:note_id, :status, :failure)"
                    ),
                    {"note_id": str(NOTE), "status": status, "failure": failure},
                )


@pytest.mark.parametrize(
    ("status", "blocks_second"),
    [
        (AttemptStatus.PREPARED, True),
        (AttemptStatus.RETRYABLE_FAILURE, True),
        (AttemptStatus.UNKNOWN_APPLY_RESULT, True),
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
    if status is AttemptStatus.RETRYABLE_FAILURE:
        first = _retry()
        await store.save_retryable_failure(first)
    else:
        await store.save_prepared(first)
    if status not in (AttemptStatus.PREPARED, AttemptStatus.RETRYABLE_FAILURE):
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
        assert await store.find_unresolved_attempt(NOTE) == second


async def test_save_prepared는_되돌린_앱이_읽을_해시_칸을_같이_쓴다(
    repository: RepositoryFixture,
) -> None:
    """옛 앱은 `snapshot_key`·`payload`·`payload_hash` 가 다 있어야 payload 로 봅니다."""
    store, factory = repository
    attempt = _attempt()
    await store.save_prepared(attempt)

    async with factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT snapshot_key, payload_hash FROM live_context_attempts "
                    "WHERE run_key = :run_key"
                ),
                {"run_key": str(attempt.run_key)},
            )
        ).one()
    digest = hashlib.sha256(attempt.payload or b"").hexdigest()
    assert row == (digest, digest)


async def test_retry에서_승격된_PREPARED도_해시_칸을_채운다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    retry = _retry()
    await store.save_retryable_failure(retry)
    prepared = replace(retry, payload=b"payload", status=AttemptStatus.PREPARED, failure=None)
    await store.promote_prepared(prepared)

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT payload_hash FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(retry.run_key)},
            )
        ).one()
    assert row == (hashlib.sha256(b"payload").hexdigest(),)


async def test_save_prepared는_PREPARED_status만_허용한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository

    with pytest.raises(ValueError):
        await store.save_prepared(replace(_attempt(), status=AttemptStatus.STALE))

    assert await store.load_progress(NOTE) is None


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

    assert await store.find_unresolved_attempt(NOTE) is None
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 3, 3)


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

    assert await store.find_unresolved_attempt(NOTE) is None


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
    assert await store.find_unresolved_attempt(NOTE) is None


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

    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 5, 5)


@pytest.mark.parametrize(
    ("status", "remains_unresolved"),
    [
        (AttemptStatus.UNKNOWN_APPLY_RESULT, True),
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

    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 3)
    unresolved = await store.find_unresolved_attempt(NOTE)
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

    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 2, 3)
    assert await store.find_unresolved_attempt(NOTE) == second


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

    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 10)
    assert await store.find_unresolved_attempt(NOTE) == attempt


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
    assert await store.load_progress(NOTE) == LiveProgress(NOTE, 0, 3)
    assert await store.find_unresolved_attempt(NOTE) == attempt


async def test_terminal_update가_run_key와_payload를_바꾸지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    attempt = _attempt()
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(attempt)

    changed = replace(attempt, payload=b"changed")
    await store.commit_terminal(
        changed,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=3,
    )

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT run_key, payload FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(RUN_1)},
            )
        ).one()
    assert row == (str(RUN_1), attempt.payload)


async def test_없는_note의_진행은_None이다(repository: RepositoryFixture) -> None:
    store, _ = repository

    assert await store.load_progress(OTHER_NOTE) is None


async def test_재전송_횟수는_미해결_attempt에만_오른다(repository: RepositoryFixture) -> None:
    """**인자가 아니라 잠근 row 를 봅니다.**

    낡은 `PREPARED` DTO 를 들고 오면 인자 검사는 지나갑니다 — 그것으로 끝난 run 의
    횟수를 올리면 그 뒤 recovery 가 완료된 payload 를 다시 PUT 합니다.
    """
    store, _ = repository
    attempt = _attempt()
    await store.save_prepared(attempt)
    await store.commit_terminal(
        attempt,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=attempt.to_sequence,
    )

    with pytest.raises(ValueError, match="미해결"):
        await store.count_republish(attempt)


async def test_재전송_횟수는_payload를_지키며_오른다(repository: RepositoryFixture) -> None:
    """payload 를 버리면 다시 보낼 것이 없어집니다."""
    store, _ = repository
    attempt = _attempt()
    await store.save_prepared(attempt)

    counted = await store.count_republish(attempt)

    assert (counted.republish_count, counted.payload) == (1, attempt.payload)


async def test_save_prepared는_주기_기록을_record에_싣는다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    record: dict[str, JsonValue] = {"window": ["01JAAAAAAAAAA"], "unindexed": 0}
    await store.save_prepared(replace(_attempt(), record=record))

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT record FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(RUN_1)},
            )
        ).one()
    assert row == (record,)


async def test_기록_없는_시도의_record는_NULL이다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    await store.save_prepared(_attempt())

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT record FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(RUN_1)},
            )
        ).one()
    assert row == (None,)


async def test_retry에서_승격된_PREPARED도_주기_기록을_싣는다(
    repository: RepositoryFixture,
) -> None:
    store, factory = repository
    retry = _retry()
    await store.save_retryable_failure(retry)
    record: dict[str, JsonValue] = {"proposals": []}
    await store.promote_prepared(
        replace(
            retry,
            payload=b"payload",
            status=AttemptStatus.PREPARED,
            failure=None,
            record=record,
        )
    )

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT record FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(retry.run_key)},
            )
        ).one()
    assert row == (record,)


async def test_회수로_끝낸_시도는_기록을_지우지_않는다(
    repository: RepositoryFixture,
) -> None:
    """회수 경로는 원장 행에서 attempt 를 다시 읽습니다 — 그 DTO 에는 기록이 없습니다.

    그것을 그대로 써서 terminal 로 닫을 때 컬럼을 같이 덮으면, 되짚을 주기가 회수 하나마다
    통째로 사라집니다.
    """
    store, factory = repository
    record: dict[str, JsonValue] = {"schema_version": 1, "proposals": []}
    await store.save_boundary(NOTE, 3)
    await store.save_prepared(replace(_attempt(), record=record))

    recovered = await store.find_unresolved_attempt(NOTE)
    assert recovered is not None
    await store.commit_terminal(
        recovered, status=AttemptStatus.PROCESSED, failure=None, watermark_sequence=3
    )

    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT record FROM live_context_attempts WHERE run_key = :run_key"),
                {"run_key": str(RUN_1)},
            )
        ).one()
    assert row == (record,)
