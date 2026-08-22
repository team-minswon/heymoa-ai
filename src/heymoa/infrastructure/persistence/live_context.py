from sqlalchemy import BigInteger, LargeBinary, String, Text, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.live_dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.engine import Base

__all__ = ["PgLiveProgressRepository"]

_UNRESOLVED_STATUSES = (
    AttemptStatus.PREPARED,
    AttemptStatus.RETRYABLE_FAILURE,
    AttemptStatus.UNKNOWN_APPLY_RESULT,
    AttemptStatus.BLOCKED_CONTRACT,
    AttemptStatus.BLOCKED_AUTH,
    AttemptStatus.STOPPED_NOT_FOUND,
)
_WATERMARK_STATUSES = (AttemptStatus.PROCESSED, AttemptStatus.ABANDONED)
_TERMINAL_STATUSES = (*_WATERMARK_STATUSES, AttemptStatus.STALE)


class LiveContextProgressRow(Base):
    __tablename__ = "live_context_progress"

    note_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    watermark_sequence: Mapped[int] = mapped_column(BigInteger, default=0)
    boundary_sequence: Mapped[int | None] = mapped_column(BigInteger)


class LiveContextAttemptRow(Base):
    __tablename__ = "live_context_attempts"

    run_key: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    from_sequence: Mapped[int] = mapped_column(BigInteger)
    to_sequence: Mapped[int] = mapped_column(BigInteger)
    snapshot_key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    retry_count: Mapped[int]
    payload: Mapped[bytes] = mapped_column(LargeBinary)
    payload_hash: Mapped[str] = mapped_column(Text)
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

    async def unresolved(self, note_id: Tsid) -> PreparedAttempt | None:
        statement = select(LiveContextAttemptRow).where(
            LiveContextAttemptRow.note_id == str(note_id),
            LiveContextAttemptRow.status.in_(status.value for status in _UNRESOLVED_STATUSES),
        )
        async with self._session_factory() as session:
            row = await session.scalar(statement)
        return None if row is None else _to_attempt(row)

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        if attempt.status is not AttemptStatus.PREPARED:
            raise ValueError("새 attempt는 PREPARED 상태여야 합니다")
        progress = insert(LiveContextProgressRow).values(
            note_id=str(attempt.note_id),
            watermark_sequence=0,
            boundary_sequence=None,
        )
        progress = progress.on_conflict_do_nothing(index_elements=[LiveContextProgressRow.note_id])
        async with self._session_factory() as session, session.begin():
            await session.execute(progress)
            session.add(
                LiveContextAttemptRow(
                    run_key=str(attempt.run_key),
                    note_id=str(attempt.note_id),
                    from_sequence=attempt.from_sequence,
                    to_sequence=attempt.to_sequence,
                    snapshot_key=attempt.snapshot_key,
                    status=attempt.status.value,
                    retry_count=attempt.retry_count,
                    payload=attempt.payload,
                    payload_hash=attempt.payload_hash,
                    failure=attempt.failure,
                )
            )

    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None:
        async with self._session_factory() as session, session.begin():
            attempt_row, progress_row = await _lock_ledger(session, attempt)
            if _is_terminal_replay(attempt_row, attempt, status, failure, watermark_sequence):
                return
            attempt_row.status = status.value
            attempt_row.failure = failure
            attempt_row.retry_count = attempt.retry_count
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
