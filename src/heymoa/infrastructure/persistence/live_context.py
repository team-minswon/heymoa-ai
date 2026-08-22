from typing import cast

from sqlalchemy import BigInteger, LargeBinary, String, Text, select
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.live_dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.engine import Base

__all__ = ["PgLiveProgressRepository"]

_UNRESOLVED_STATUSES = (
    AttemptStatus.PREPARED,
    AttemptStatus.RETRYABLE_FAILURE,
    AttemptStatus.UNKNOWN_APPLY_RESULT,
)
_WATERMARK_STATUSES = (AttemptStatus.PROCESSED, AttemptStatus.ABANDONED)
_TERMINAL_STATUSES = (*_WATERMARK_STATUSES, AttemptStatus.STALE)
_COMMIT_STATUSES = (AttemptStatus.UNKNOWN_APPLY_RESULT, *_TERMINAL_STATUSES)


class LiveContextProgressRow(Base):
    __tablename__ = "live_context_progress"

    note_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    watermark_sequence: Mapped[int] = mapped_column(BigInteger, default=0)
    boundary_sequence: Mapped[int | None] = mapped_column(BigInteger)
    lane_status: Mapped[str] = mapped_column(String(32), default=LaneStatus.ACTIVE.value)
    lane_failure: Mapped[str | None] = mapped_column(Text)


class LiveContextAttemptRow(Base):
    __tablename__ = "live_context_attempts"

    run_key: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    from_sequence: Mapped[int] = mapped_column(BigInteger)
    to_sequence: Mapped[int] = mapped_column(BigInteger)
    snapshot_key: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    retry_count: Mapped[int]
    payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    payload_hash: Mapped[str | None] = mapped_column(Text)
    failure: Mapped[str | None] = mapped_column(Text)


class PgLiveProgressRepository(LiveProgressRepository):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, note_id: Tsid) -> LiveProgress | None:
        async with self._session_factory() as session:
            row = await session.get(LiveContextProgressRow, str(note_id))
        return None if row is None else _to_progress(row)

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress:
        if boundary_sequence < 0:
            raise ValueError("종료 경계는 음수일 수 없습니다")
        statement = (
            insert(LiveContextProgressRow)
            .values(
                note_id=str(note_id),
                watermark_sequence=0,
                boundary_sequence=boundary_sequence,
                lane_status=LaneStatus.ACTIVE.value,
                lane_failure=None,
            )
            .on_conflict_do_update(
                index_elements=[LiveContextProgressRow.note_id],
                set_={"boundary_sequence": boundary_sequence},
                where=(
                    (
                        LiveContextProgressRow.boundary_sequence.is_(None)
                        | (LiveContextProgressRow.boundary_sequence == boundary_sequence)
                    )
                    & (LiveContextProgressRow.watermark_sequence <= boundary_sequence)
                ),
            )
            .returning(LiveContextProgressRow)
        )
        async with self._session_factory() as session, session.begin():
            row = (await session.scalars(statement)).one_or_none()
            if row is None:
                raise ValueError("종료 경계는 저장한 뒤 바꿀 수 없습니다")
            return _to_progress(row)

    async def block_lane(self, note_id: Tsid, *, status: LaneStatus, failure: str) -> LiveProgress:
        if status is LaneStatus.ACTIVE or not failure:
            raise ValueError("차단 상태와 실패 원인이 필요합니다")
        statement = (
            insert(LiveContextProgressRow)
            .values(
                note_id=str(note_id),
                watermark_sequence=0,
                boundary_sequence=None,
                lane_status=status.value,
                lane_failure=failure,
            )
            .on_conflict_do_update(
                index_elements=[LiveContextProgressRow.note_id],
                set_={"lane_status": status.value, "lane_failure": failure},
            )
            .returning(LiveContextProgressRow)
        )
        async with self._session_factory() as session, session.begin():
            return _to_progress((await session.scalars(statement)).one())

    async def resume_lane(self, note_id: Tsid) -> LiveProgress:
        async with self._session_factory() as session, session.begin():
            row = await session.scalar(
                select(LiveContextProgressRow)
                .where(LiveContextProgressRow.note_id == str(note_id))
                .with_for_update()
            )
            if row is None:
                raise ValueError("저장된 lane을 찾을 수 없습니다")
            row.lane_status = LaneStatus.ACTIVE.value
            row.lane_failure = None
            await session.flush()
            return _to_progress(row)

    async def unresolved(self, note_id: Tsid) -> PreparedAttempt | None:
        statement = select(LiveContextAttemptRow).where(
            LiveContextAttemptRow.note_id == str(note_id),
            LiveContextAttemptRow.status.in_(status.value for status in _UNRESOLVED_STATUSES),
        )
        async with self._session_factory() as session:
            row = await session.scalar(statement)
        return None if row is None else _to_attempt(row)

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        _validate_prepared(attempt)
        async with self._session_factory() as session, session.begin():
            await session.execute(_ensure_progress(attempt.note_id))
            session.add(_attempt_row(attempt))

    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None:
        _validate_retry(attempt)
        values = _attempt_values(attempt)
        statement = insert(LiveContextAttemptRow).values(**values)
        excluded = statement.excluded
        same_identity = (
            (LiveContextAttemptRow.note_id == excluded.note_id)
            & (LiveContextAttemptRow.from_sequence == excluded.from_sequence)
            & (LiveContextAttemptRow.to_sequence == excluded.to_sequence)
            & (LiveContextAttemptRow.status == AttemptStatus.RETRYABLE_FAILURE.value)
        )
        monotonic = (excluded.retry_count > LiveContextAttemptRow.retry_count) | (
            (excluded.retry_count == LiveContextAttemptRow.retry_count)
            & LiveContextAttemptRow.failure.is_not_distinct_from(excluded.failure)
        )
        upsert = statement.on_conflict_do_update(
            index_elements=[LiveContextAttemptRow.run_key],
            set_={"retry_count": excluded.retry_count, "failure": excluded.failure},
            where=same_identity & monotonic,
        ).returning(LiveContextAttemptRow.run_key)
        async with self._session_factory() as session, session.begin():
            await session.execute(_ensure_progress(attempt.note_id))
            if (await session.scalar(upsert)) is None:
                raise ValueError("retry attempt의 identity와 count는 바꿀 수 없습니다")

    async def promote_prepared(self, attempt: PreparedAttempt) -> None:
        _validate_prepared(attempt)
        async with self._session_factory() as session, session.begin():
            row = await _lock_attempt(session, attempt.run_key)
            if (
                row is None
                or row.status != AttemptStatus.RETRYABLE_FAILURE.value
                or not _same_identity(row, attempt)
                or row.retry_count != attempt.retry_count
            ):
                raise ValueError("같은 retry attempt만 PREPARED로 승격할 수 있습니다")
            row.snapshot_key = attempt.snapshot_key
            row.payload = attempt.payload
            row.payload_hash = attempt.payload_hash
            row.status = AttemptStatus.PREPARED.value
            row.failure = attempt.failure

    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None:
        if status not in _COMMIT_STATUSES:
            raise ValueError("commit 가능한 상태를 지정해야 합니다")
        async with self._session_factory() as session, session.begin():
            attempt_row, progress_row = await _lock_ledger(session, attempt)
            if not _same_identity(attempt_row, attempt):
                raise ValueError("attempt의 identity는 바꿀 수 없습니다")
            if _is_terminal_replay(attempt_row, attempt, status, failure, watermark_sequence):
                return
            if AttemptStatus(attempt_row.status) not in _UNRESOLVED_STATUSES:
                raise ValueError("unresolved attempt만 terminal로 닫을 수 있습니다")
            attempt_row.status = status.value
            attempt_row.failure = failure
            attempt_row.retry_count = attempt.retry_count
            await session.flush()
            if status in _WATERMARK_STATUSES:
                _advance_watermark(progress_row, attempt_row.to_sequence, watermark_sequence)


async def _lock_ledger(
    session: AsyncSession, attempt: PreparedAttempt
) -> tuple[LiveContextAttemptRow, LiveContextProgressRow]:
    attempt_row = await session.scalar(
        select(LiveContextAttemptRow)
        .where(LiveContextAttemptRow.run_key == str(attempt.run_key))
        .with_for_update()
    )
    if attempt_row is None or attempt_row.note_id != str(attempt.note_id):
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    progress_row = await session.scalar(
        select(LiveContextProgressRow)
        .where(LiveContextProgressRow.note_id == str(attempt.note_id))
        .with_for_update()
    )
    if progress_row is None:
        raise ValueError("저장된 진행 상태를 찾을 수 없습니다")
    return attempt_row, progress_row


async def _lock_attempt(session: AsyncSession, run_key: Tsid) -> LiveContextAttemptRow | None:
    return cast(
        LiveContextAttemptRow | None,
        await session.scalar(
            select(LiveContextAttemptRow)
            .where(LiveContextAttemptRow.run_key == str(run_key))
            .with_for_update()
        ),
    )


def _ensure_progress(note_id: Tsid) -> Insert:
    return (
        insert(LiveContextProgressRow)
        .values(
            note_id=str(note_id),
            watermark_sequence=0,
            boundary_sequence=None,
            lane_status=LaneStatus.ACTIVE.value,
            lane_failure=None,
        )
        .on_conflict_do_nothing(index_elements=[LiveContextProgressRow.note_id])
    )


def _attempt_values(attempt: PreparedAttempt) -> dict[str, object]:
    return {
        "run_key": str(attempt.run_key),
        "note_id": str(attempt.note_id),
        "from_sequence": attempt.from_sequence,
        "to_sequence": attempt.to_sequence,
        "snapshot_key": attempt.snapshot_key,
        "status": attempt.status.value,
        "retry_count": attempt.retry_count,
        "payload": attempt.payload,
        "payload_hash": attempt.payload_hash,
        "failure": attempt.failure,
    }


def _attempt_row(attempt: PreparedAttempt) -> LiveContextAttemptRow:
    return LiveContextAttemptRow(**_attempt_values(attempt))


def _validate_prepared(attempt: PreparedAttempt) -> None:
    if attempt.status is not AttemptStatus.PREPARED or None in (
        attempt.snapshot_key,
        attempt.payload,
        attempt.payload_hash,
    ):
        raise ValueError("완성된 PREPARED attempt가 필요합니다")


def _validate_retry(attempt: PreparedAttempt) -> None:
    trio = (attempt.snapshot_key, attempt.payload, attempt.payload_hash)
    if (
        attempt.status is not AttemptStatus.RETRYABLE_FAILURE
        or any(value is not None for value in trio)
        or attempt.retry_count <= 0
        or attempt.failure is None
    ):
        raise ValueError("payload 전 RETRYABLE_FAILURE attempt가 필요합니다")


def _same_identity(row: LiveContextAttemptRow, attempt: PreparedAttempt) -> bool:
    return (
        row.run_key == str(attempt.run_key)
        and row.note_id == str(attempt.note_id)
        and row.from_sequence == attempt.from_sequence
        and row.to_sequence == attempt.to_sequence
    )


def _is_terminal_replay(
    row: LiveContextAttemptRow,
    attempt: PreparedAttempt,
    status: AttemptStatus,
    failure: str | None,
    watermark_sequence: int | None,
) -> bool:
    current = AttemptStatus(row.status)
    if current not in _TERMINAL_STATUSES:
        return False
    same_result = (
        current is status
        and row.failure == failure
        and row.retry_count == attempt.retry_count
        and (status not in _WATERMARK_STATUSES or watermark_sequence == row.to_sequence)
    )
    if not same_result:
        raise ValueError("terminal attempt의 결과는 바꿀 수 없습니다")
    return True


def _advance_watermark(
    row: LiveContextProgressRow,
    attempt_to_sequence: int,
    watermark_sequence: int | None,
) -> None:
    if watermark_sequence is None:
        raise ValueError("terminal 상태에는 watermark가 필요합니다")
    if watermark_sequence != attempt_to_sequence:
        raise ValueError("watermark는 attempt 종료 sequence와 같아야 합니다")
    if watermark_sequence < row.watermark_sequence:
        raise ValueError("watermark는 후퇴할 수 없습니다")
    if row.boundary_sequence is not None and watermark_sequence > row.boundary_sequence:
        raise ValueError("watermark는 종료 경계를 넘을 수 없습니다")
    row.watermark_sequence = watermark_sequence


def _to_progress(row: LiveContextProgressRow) -> LiveProgress:
    return LiveProgress(
        note_id=parse_tsid(row.note_id),
        watermark_sequence=row.watermark_sequence,
        boundary_sequence=row.boundary_sequence,
        lane_status=LaneStatus(row.lane_status),
        lane_failure=row.lane_failure,
    )


def _to_attempt(row: LiveContextAttemptRow) -> PreparedAttempt:
    return PreparedAttempt(
        run_key=parse_tsid(row.run_key),
        note_id=parse_tsid(row.note_id),
        from_sequence=row.from_sequence,
        to_sequence=row.to_sequence,
        snapshot_key=row.snapshot_key,
        payload=row.payload,
        payload_hash=row.payload_hash,
        status=AttemptStatus(row.status),
        retry_count=row.retry_count,
        failure=row.failure,
    )
