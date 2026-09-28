from collections.abc import Sequence

from sqlalchemy import Select, and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.live.dispatch import LiveNoteState, LiveProgress, PreparedAttempt
from heymoa.application.dto.live.transitions import DurableTransition
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.domain.value_objects.live_dispatch import (
    COMMIT_STATUSES,
    UNRESOLVED_STATUSES,
    WATERMARK_STATUSES,
    AttemptStatus,
    LaneStatus,
)
from heymoa.infrastructure.persistence.live.ledger import lock_attempt, lock_ledger
from heymoa.infrastructure.persistence.live.reconciliation import reconcile
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)
from heymoa.infrastructure.persistence.live.statements import (
    attempt_row_query,
    boundary_upsert_statement,
    ensure_progress_statement,
    lane_upsert_statement,
    promote_row,
    retry_upsert_statement,
)
from heymoa.infrastructure.persistence.live.transitions import (
    advance_watermark,
    committed_retry_count,
    has_same_identity,
    is_terminal_replay,
    to_attempt,
    to_progress,
)

__all__ = ["PgLiveProgressRepository"]


class PgLiveProgressRepository(LiveProgressRepository):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load_progress(self, note_id: Tsid) -> LiveProgress | None:
        async with self._session_factory() as session:
            row = await session.get(LiveContextProgressRecord, str(note_id))
        return None if row is None else to_progress(row)

    async def load_state(self, note_id: Tsid) -> LiveNoteState:
        statement = _state_query().where(LiveContextProgressRecord.note_id == str(note_id))
        async with self._session_factory() as session:
            row = (await session.execute(statement)).first()
        if row is None:
            return LiveNoteState(None, None)
        return _to_state(*row)

    async def load_states(self, note_ids: Sequence[Tsid]) -> dict[Tsid, LiveNoteState]:
        if not note_ids:
            return {}
        statement = _state_query().where(
            LiveContextProgressRecord.note_id.in_([str(note_id) for note_id in note_ids])
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return {
            parse_tsid(progress.note_id): _to_state(progress, attempt) for progress, attempt in rows
        }

    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        """아직 밀린 회의입니다. **둘을 합집합으로 뽑습니다.**

        하나로 `OR` 하면 어느 쪽 부분 색인도 못 씁니다 — predicate 를 만족한다고 증명이
        안 되기 때문입니다. 갈라 두면 각 갈래가 자기 색인을 씁니다: 밀린 진행은
        `ix_live_context_progress_pending`, 미해결 시도는 `uq_live_context_attempts_unresolved_note`.
        `live_context_progress` 는 영구 보존이라 이 차이가 끝난 회의 수만큼 벌어집니다.
        """
        active = LiveContextProgressRecord.lane_status == LaneStatus.ACTIVE.value
        behind = select(LiveContextProgressRecord.note_id).where(
            active,
            or_(
                LiveContextProgressRecord.boundary_sequence.is_(None),
                LiveContextProgressRecord.watermark_sequence
                < LiveContextProgressRecord.boundary_sequence,
            ),
        )
        unresolved = (
            select(LiveContextProgressRecord.note_id)
            .join(
                LiveContextAttemptRecord,
                LiveContextAttemptRecord.note_id == LiveContextProgressRecord.note_id,
            )
            .where(
                active,
                LiveContextAttemptRecord.status.in_(status.value for status in UNRESOLVED_STATUSES),
            )
        )
        statement = behind.union(unresolved).order_by(LiveContextProgressRecord.note_id)
        async with self._session_factory() as session:
            note_ids = (await session.scalars(statement)).all()
        return tuple(parse_tsid(note_id) for note_id in note_ids)

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress:
        if boundary_sequence < 0:
            raise ValueError("종료 경계는 음수일 수 없습니다")
        statement = boundary_upsert_statement(note_id, boundary_sequence)
        async with self._session_factory() as session, session.begin():
            row = (await session.scalars(statement)).one_or_none()
            if row is None:
                raise ValueError("종료 경계는 저장한 뒤 바꿀 수 없습니다")
            return to_progress(row)

    async def block_lane(self, note_id: Tsid, *, status: LaneStatus, failure: str) -> LiveProgress:
        if status is LaneStatus.ACTIVE or not failure:
            raise ValueError("차단 상태와 실패 원인이 필요합니다")
        async with self._session_factory() as session, session.begin():
            row = (await session.scalars(lane_upsert_statement(note_id, status, failure))).one()
            return to_progress(row)

    async def resume_lane(self, note_id: Tsid) -> LiveProgress:
        async with self._session_factory() as session, session.begin():
            row = await session.scalar(
                select(LiveContextProgressRecord)
                .where(LiveContextProgressRecord.note_id == str(note_id))
                .with_for_update()
            )
            if row is None:
                raise ValueError("저장된 lane을 찾을 수 없습니다")
            row.lane_status = LaneStatus.ACTIVE.value
            row.lane_failure = None
            await session.flush()
            return to_progress(row)

    async def resume_auth_blocked(self) -> tuple[Tsid, ...]:
        statement = (
            update(LiveContextProgressRecord)
            .where(LiveContextProgressRecord.lane_status == LaneStatus.BLOCKED_AUTH.value)
            .values(lane_status=LaneStatus.ACTIVE.value, lane_failure=None)
            .returning(LiveContextProgressRecord.note_id)
        )
        async with self._session_factory() as session, session.begin():
            note_ids = (await session.scalars(statement)).all()
        return tuple(parse_tsid(note_id) for note_id in note_ids)

    async def find_unresolved_attempt(self, note_id: Tsid) -> PreparedAttempt | None:
        statement = select(LiveContextAttemptRecord).where(
            LiveContextAttemptRecord.note_id == str(note_id),
            LiveContextAttemptRecord.status.in_(status.value for status in UNRESOLVED_STATUSES),
        )
        async with self._session_factory() as session:
            row = await session.scalar(statement)
        return None if row is None else to_attempt(row)

    async def save_prepared(self, attempt: PreparedAttempt) -> None:
        attempt.require_direct_prepared()
        async with self._session_factory() as session, session.begin():
            await session.execute(ensure_progress_statement(attempt.note_id))
            session.add(attempt_row_query(attempt))

    async def save_retryable_failure(self, attempt: PreparedAttempt) -> None:
        attempt.require_retry()
        async with self._session_factory() as session, session.begin():
            await session.execute(ensure_progress_statement(attempt.note_id))
            if (await session.scalar(retry_upsert_statement(attempt))) is None:
                raise ValueError("retry attempt의 identity와 count는 바꿀 수 없습니다")

    async def promote_prepared(self, attempt: PreparedAttempt) -> None:
        attempt.require_prepared()
        async with self._session_factory() as session, session.begin():
            row = await lock_attempt(session, attempt.run_key)
            if row is None or not _can_promote(row, attempt):
                raise ValueError("같은 retry attempt만 PREPARED로 승격할 수 있습니다")
            promote_row(row, attempt)

    async def count_republish(self, attempt: PreparedAttempt) -> PreparedAttempt:
        """**잠근 row 를 보고 셉니다.** 인자만 보면 낡은 DTO 로 끝난 run 의 횟수가 오릅니다.

        그러면 그 뒤 recovery 가 완료된 payload 를 다시 PUT 하거나 terminal 변경 오류로
        그 note 가 한 tick 을 통째로 잃습니다.
        """
        attempt.require_unresolved_payload()
        async with self._session_factory() as session, session.begin():
            row = await lock_attempt(session, attempt.run_key)
            if row is None:
                raise ValueError("재전송을 셀 attempt가 없습니다")
            if AttemptStatus(row.status) not in UNRESOLVED_STATUSES:
                raise ValueError("payload를 가진 미해결 attempt가 필요합니다")
            row.republish_count += 1
            await session.flush()
            return to_attempt(row)

    async def commit_terminal(
        self,
        attempt: PreparedAttempt,
        *,
        status: AttemptStatus,
        failure: str | None,
        watermark_sequence: int | None,
    ) -> None:
        attempt.require_shape()
        if status not in COMMIT_STATUSES:
            raise ValueError("commit 가능한 상태를 지정해야 합니다")
        async with self._session_factory() as session, session.begin():
            attempt_row_, progress_row = await lock_ledger(session, attempt)
            _validate_commit(attempt_row_, attempt, status, failure, watermark_sequence)
            if AttemptStatus(attempt_row_.status) in UNRESOLVED_STATUSES:
                await _apply_commit(
                    session,
                    attempt_row_,
                    progress_row,
                    attempt,
                    status,
                    failure,
                    watermark_sequence,
                )

    async def reconcile_timeout(self, transition: DurableTransition) -> None:
        async with self._session_factory() as session, session.begin():
            await reconcile(session, transition)


def _state_query() -> Select[tuple[LiveContextProgressRecord, LiveContextAttemptRecord]]:
    # attempt 는 `save_prepared` 가 progress 를 먼저 세우므로 progress 없이는 없습니다.
    # 그래서 progress 를 왼쪽에 두고 한 번에 읽습니다.
    return (
        select(LiveContextProgressRecord, LiveContextAttemptRecord)
        .select_from(LiveContextProgressRecord)
        .outerjoin(
            LiveContextAttemptRecord,
            and_(
                LiveContextAttemptRecord.note_id == LiveContextProgressRecord.note_id,
                LiveContextAttemptRecord.status.in_(status.value for status in UNRESOLVED_STATUSES),
            ),
        )
    )


def _to_state(
    progress: LiveContextProgressRecord, attempt: LiveContextAttemptRecord | None
) -> LiveNoteState:
    return LiveNoteState(to_progress(progress), None if attempt is None else to_attempt(attempt))


def _can_promote(row: LiveContextAttemptRecord, attempt: PreparedAttempt) -> bool:
    return (
        row.status == AttemptStatus.RETRYABLE_FAILURE.value
        and has_same_identity(row, attempt)
        and row.retry_count == attempt.retry_count
    )


def _validate_commit(
    row: LiveContextAttemptRecord,
    attempt: PreparedAttempt,
    status: AttemptStatus,
    failure: str | None,
    watermark_sequence: int | None,
) -> None:
    if not has_same_identity(row, attempt):
        raise ValueError("attempt의 identity는 바꿀 수 없습니다")
    if is_terminal_replay(row, status, failure, watermark_sequence):
        return
    if AttemptStatus(row.status) not in UNRESOLVED_STATUSES:
        raise ValueError("unresolved attempt만 terminal로 닫을 수 있습니다")


async def _apply_commit(
    session: AsyncSession,
    row: LiveContextAttemptRecord,
    progress: LiveContextProgressRecord,
    attempt: PreparedAttempt,
    status: AttemptStatus,
    failure: str | None,
    watermark_sequence: int | None,
) -> None:
    row.retry_count = committed_retry_count(row, attempt, status)
    row.status = status.value
    row.failure = failure
    await session.flush()
    if status in WATERMARK_STATUSES:
        advance_watermark(progress, row.to_sequence, watermark_sequence)
