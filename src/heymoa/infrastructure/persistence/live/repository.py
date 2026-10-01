# 진행 행과 시도 로그를 같은 트랜잭션 규칙으로 함께 고치는 저장소라 250줄을 넘어도 한 파일에 둡니다.
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import (
    Select,
    Table,
    Update,
    all_,
    and_,
    bindparam,
    exists,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from heymoa.application.dto.live.dispatch import Attempt, LiveNoteState, LiveProgress
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.indexing import LiveIndexProgress, UnindexedNote
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.relations import RelationArrivals, RelationLeases, UnjudgedNote
from heymoa.domain.value_objects.live_dispatch import (
    UNDELIVERED_FAILURES,
    AttemptStatus,
    LaneStatus,
    next_watermark,
)
from heymoa.domain.value_objects.proposal import ProposalStatus
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)
from heymoa.infrastructure.persistence.live.statements import (
    boundary_upsert_statement,
    ensure_progress_statement,
    lane_upsert_statement,
    open_attempt_statement,
    to_attempt,
    to_progress,
)
from heymoa.infrastructure.persistence.search.rows.proposal import ProposalIndexRecord

__all__ = ["PgLiveProgressRepository"]

_OPEN = LiveContextAttemptRecord.status == AttemptStatus.STARTED.value


_ATTEMPTS = cast(Table, LiveContextAttemptRecord.__table__)


class PgLiveProgressRepository(
    LiveProgressRepository, LiveIndexProgress, RelationArrivals, RelationLeases
):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock

    async def load_progress(self, note_id: Tsid) -> LiveProgress | None:
        async with self._session_factory() as session:
            row = await session.get(LiveContextProgressRecord, str(note_id))
        return None if row is None else to_progress(row)

    async def load_state(self, note_id: Tsid) -> LiveNoteState:
        statement = (
            _state_query(self._clock())
            .where(LiveContextProgressRecord.note_id == str(note_id))
            .order_by(LiveContextAttemptRecord.started_at)
            .limit(1)
        )
        async with self._session_factory() as session:
            row = (await session.execute(statement)).first()
        if row is None:
            return LiveNoteState(None, None)
        return _to_state(*row)

    async def load_states(self, note_ids: Sequence[Tsid]) -> dict[Tsid, LiveNoteState]:
        """열린 시도는 회의마다 하나뿐이라(`ix_live_context_attempts_open`) 한 줄씩 옵니다."""
        if not note_ids:
            return {}
        statement = _state_query(self._clock()).where(
            LiveContextProgressRecord.note_id.in_([str(note_id) for note_id in note_ids])
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return {parse_tsid(row[0].note_id): _to_state(*row) for row in rows}

    async def pending_note_ids(self) -> tuple[Tsid, ...]:
        """아직 밀린 회의입니다. **둘을 합집합으로 뽑습니다.**

        하나로 `OR` 하면 어느 쪽 부분 색인도 못 씁니다. 갈라 두면 각 갈래가 자기 색인을
        씁니다: 밀린 진행은 `ix_live_context_progress_pending`, 열린 시도는
        `ix_live_context_attempts_open`, 대기 칸은 `ix_live_context_attempts_waiting`.
        끝난 회의도 다시 들 때가 된 대기 칸이 있으면 듭니다 — 재처리는 회의가 끝난 뒤에 주로
        돕니다. 때가 안 된 대기 칸은 안 들어서 끝난 회의를 매 tick 훑지 않습니다.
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
        joined = select(LiveContextProgressRecord.note_id).join(
            LiveContextAttemptRecord,
            LiveContextAttemptRecord.note_id == LiveContextProgressRecord.note_id,
        )
        open_attempts = joined.where(active, _OPEN)
        waiting = joined.where(
            active,
            LiveContextAttemptRecord.status == AttemptStatus.FAILED.value,
            LiveContextAttemptRecord.next_attempt_at <= self._clock(),
        )
        statement = behind.union(open_attempts, waiting).order_by(LiveContextProgressRecord.note_id)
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

    async def count_deliveries(self, note_id: Tsid, from_sequence: int) -> int:
        statement = select(func.count()).where(
            LiveContextAttemptRecord.note_id == str(note_id),
            LiveContextAttemptRecord.from_sequence == from_sequence,
            or_(
                LiveContextAttemptRecord.failure.is_(None),
                LiveContextAttemptRecord.failure.not_in(UNDELIVERED_FAILURES),
            ),
        )
        async with self._session_factory() as session:
            return int(await session.scalar(statement) or 0)

    async def load_processed_ranges(self, note_id: Tsid) -> tuple[tuple[int, int], ...]:
        statement = (
            select(LiveContextAttemptRecord.from_sequence, LiveContextAttemptRecord.to_sequence)
            .where(
                LiveContextAttemptRecord.note_id == str(note_id),
                LiveContextAttemptRecord.status == AttemptStatus.PROCESSED.value,
            )
            .order_by(LiveContextAttemptRecord.from_sequence)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return tuple((start, end) for start, end in rows)

    async def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]:
        statement = select(LiveContextProgressRecord.relation_judged).where(
            LiveContextProgressRecord.note_id == str(note_id)
        )
        async with self._session_factory() as session:
            judged = await session.scalar(statement)
        return frozenset(judged or ())

    async def find_unjudged_notes(self, limit: int) -> tuple[UnjudgedNote, ...]:
        progress, index = LiveContextProgressRecord, ProposalIndexRecord
        statement = (
            select(
                progress.note_id,
                progress.watermark_sequence,
                func.array_agg(index.candidate_id),
            )
            .join(index, index.note_id == progress.note_id)
            .where(
                progress.lane_status == LaneStatus.ACTIVE.value,
                progress.watermark_sequence > 0,
                progress.boundary_sequence.is_(None),
                index.status == ProposalStatus.OPEN.value,
                index.candidate_id != all_(progress.relation_judged),
            )
            .group_by(progress.note_id, progress.watermark_sequence)
            .order_by(progress.note_id)
            .limit(limit)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return tuple(
            UnjudgedNote(parse_tsid(note_id), watermark, frozenset(ids))
            for note_id, watermark, ids in rows
        )

    async def record_judged_propositions(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        column = LiveContextProgressRecord.relation_judged
        statement = (
            update(LiveContextProgressRecord)
            .where(LiveContextProgressRecord.note_id == str(note_id))
            .values(
                relation_judged=func.array_cat(
                    column, bindparam("judged", list(propositions), type_=column.type)
                )
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(ensure_progress_statement(note_id))
            await session.execute(statement)

    async def take_relation_lease(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        progress = LiveContextProgressRecord
        expires_at = progress.relation_lease_expires_at
        statement = (
            update(progress)
            .where(
                progress.note_id == str(note_id),
                or_(expires_at.is_(None), expires_at <= func.now()),
            )
            .values(
                relation_lease_owner=str(owner),
                relation_lease_expires_at=func.now() + timedelta(seconds=seconds),
            )
            .returning(progress.note_id)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(ensure_progress_statement(note_id))
            return await session.scalar(statement) is not None

    async def release_relation_lease(self, note_id: Tsid, owner: Tsid) -> None:
        progress = LiveContextProgressRecord
        statement = (
            update(progress)
            .where(progress.note_id == str(note_id), progress.relation_lease_owner == str(owner))
            .values(relation_lease_owner=None, relation_lease_expires_at=None)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)

    async def find_waiting(self, note_id: Tsid, now: datetime) -> tuple[Attempt, ...]:
        statement = (
            select(LiveContextAttemptRecord)
            .where(
                LiveContextAttemptRecord.note_id == str(note_id),
                LiveContextAttemptRecord.status == AttemptStatus.FAILED.value,
                LiveContextAttemptRecord.next_attempt_at <= now,
            )
            .order_by(LiveContextAttemptRecord.from_sequence)
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(statement)).all()
        return tuple(to_attempt(row) for row in rows)

    async def record_relay(
        self, at: datetime, resolved: Sequence[Tsid], relayed: Mapping[Tsid, datetime]
    ) -> None:
        async with self._session_factory() as session, session.begin():
            if resolved:
                await session.execute(
                    _update_waiting().where(
                        _ATTEMPTS.c.run_key.in_([str(key) for key in resolved])
                    ),
                    {"next_attempt_at": None},
                )
            if relayed:
                await session.execute(
                    _update_waiting()
                    .where(_ATTEMPTS.c.run_key == bindparam("key"))
                    .values(relayed_at=at, next_attempt_at=bindparam("retry_at")),
                    [{"key": str(key), "retry_at": retry_at} for key, retry_at in relayed.items()],
                )

    async def pull_waiting(
        self, note_id: Tsid, at: datetime, span: tuple[int, int] | None = None
    ) -> tuple[Attempt, ...]:
        attempt = LiveContextAttemptRecord
        statement = (
            update(attempt)
            .where(
                attempt.note_id == str(note_id),
                attempt.status == AttemptStatus.FAILED.value,
                attempt.next_attempt_at.is_not(None),
            )
            .values(next_attempt_at=at)
            .returning(attempt)
        )
        if span is not None:
            start, end = span
            statement = statement.where(attempt.from_sequence <= end, attempt.to_sequence >= start)
        async with self._session_factory() as session, session.begin():
            rows = (await session.scalars(statement)).all()
        return tuple(sorted((to_attempt(row) for row in rows), key=lambda a: a.from_sequence))

    async def save_started(self, attempt: Attempt) -> bool:
        if attempt.status is not AttemptStatus.STARTED:
            raise ValueError("STARTED 시도만 세울 수 있습니다")
        async with self._session_factory() as session, session.begin():
            await session.execute(ensure_progress_statement(attempt.note_id))
            opened = await session.scalar(open_attempt_statement(attempt, self._clock()))
        return opened is not None

    async def record_processed(self, attempt: Attempt) -> None:
        if attempt.status is not AttemptStatus.PROCESSED:
            raise ValueError("PROCESSED 시도만 기록할 수 있습니다")
        async with self._session_factory() as session, session.begin():
            row, progress = await _lock_open(session, attempt)
            now = self._clock()
            _close(row, attempt, now)
            progress.processed_at = now
            progress.watermark_sequence = next_watermark(
                progress.watermark_sequence, progress.boundary_sequence, attempt.to_sequence
            )

    async def find_unindexed_notes(self, limit: int) -> tuple[UnindexedNote, ...]:
        progress = LiveContextProgressRecord
        statement = (
            select(progress.note_id, progress.boundary_sequence, progress.processed_at)
            .where(
                progress.lane_status == LaneStatus.ACTIVE.value,
                progress.processed_at.is_not(None),
                or_(progress.indexed_at.is_(None), progress.processed_at > progress.indexed_at),
                progress.boundary_sequence.is_not(None),
                progress.watermark_sequence == progress.boundary_sequence,
            )
            .order_by(progress.processed_at)
            .limit(limit)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return tuple(
            UnindexedNote(parse_tsid(note_id), boundary, processed_at)
            for note_id, boundary, processed_at in rows
        )

    async def mark_indexed(self, note_id: Tsid, processed_at: datetime) -> None:
        progress = LiveContextProgressRecord
        async with self._session_factory() as session, session.begin():
            await session.execute(
                update(progress)
                .where(
                    progress.note_id == str(note_id),
                    or_(progress.indexed_at.is_(None), progress.indexed_at < processed_at),
                )
                .values(indexed_at=processed_at)
            )

    async def record_failed(self, attempt: Attempt, *, advance_watermark: bool) -> None:
        if attempt.status is not AttemptStatus.FAILED:
            raise ValueError("FAILED 시도만 기록할 수 있습니다")
        async with self._session_factory() as session, session.begin():
            row, progress = await _lock_open(session, attempt)
            _close(row, attempt, self._clock())
            row.next_attempt_at = attempt.next_attempt_at
            if attempt.next_attempt_at is not None:
                await session.execute(_supersede_waiting(attempt))
            if advance_watermark:
                progress.watermark_sequence = next_watermark(
                    progress.watermark_sequence, progress.boundary_sequence, attempt.to_sequence
                )


def _state_query(
    now: datetime,
) -> Select[tuple[LiveContextProgressRecord, LiveContextAttemptRecord, bool]]:
    # 시도는 progress 를 먼저 세운 뒤에만 생기므로 progress 를 왼쪽에 두고 한 번에 읽습니다.
    # 대기 칸은 `ix_live_context_attempts_waiting` 부분 색인으로 봅니다.
    waiting = aliased(LiveContextAttemptRecord)
    waiting_due = exists().where(
        waiting.note_id == LiveContextProgressRecord.note_id,
        waiting.status == AttemptStatus.FAILED.value,
        waiting.next_attempt_at <= now,
    )
    return (
        select(
            LiveContextProgressRecord,
            LiveContextAttemptRecord,
            waiting_due.label("waiting_due"),
        )
        .select_from(LiveContextProgressRecord)
        .outerjoin(
            LiveContextAttemptRecord,
            and_(LiveContextAttemptRecord.note_id == LiveContextProgressRecord.note_id, _OPEN),
        )
    )


def _to_state(
    progress: LiveContextProgressRecord,
    attempt: LiveContextAttemptRecord | None,
    waiting_due: bool,
) -> LiveNoteState:
    return LiveNoteState(
        to_progress(progress), None if attempt is None else to_attempt(attempt), waiting_due
    )


def _supersede_waiting(attempt: Attempt) -> Any:
    """새 대기 칸이 덮는 옛 대기 칸을 닫습니다. 같은 구간이 두 줄로 relay 되지 않게 합니다."""
    return (
        update(LiveContextAttemptRecord)
        .where(
            LiveContextAttemptRecord.note_id == str(attempt.note_id),
            LiveContextAttemptRecord.run_key != str(attempt.run_key),
            LiveContextAttemptRecord.status == AttemptStatus.FAILED.value,
            LiveContextAttemptRecord.next_attempt_at.is_not(None),
            LiveContextAttemptRecord.from_sequence >= attempt.from_sequence,
            LiveContextAttemptRecord.to_sequence <= attempt.to_sequence,
        )
        .values(next_attempt_at=None)
    )


async def _lock_open(
    session: AsyncSession, attempt: Attempt
) -> tuple[LiveContextAttemptRecord, LiveContextProgressRecord]:
    """열린 시도 행과 진행 행을 같이 잠급니다. 이미 닫힌 행은 다시 안 닫습니다."""
    row = await session.scalar(
        select(LiveContextAttemptRecord)
        .where(LiveContextAttemptRecord.run_key == str(attempt.run_key))
        .with_for_update()
    )
    if row is None or row.note_id != str(attempt.note_id):
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    if row.status != AttemptStatus.STARTED.value:
        raise ValueError("닫힌 attempt의 결과는 바꿀 수 없습니다")
    progress = await session.scalar(
        select(LiveContextProgressRecord)
        .where(LiveContextProgressRecord.note_id == str(attempt.note_id))
        .with_for_update()
    )
    if progress is None:
        raise ValueError("저장된 진행 상태를 찾을 수 없습니다")
    return row, progress


def _close(row: LiveContextAttemptRecord, attempt: Attempt, now: datetime) -> None:
    row.status = attempt.status.value
    row.failure = attempt.failure
    row.record = attempt.record
    row.finished_at = now


def _update_waiting() -> Update:
    """대기 칸(`FAILED`)의 행만 고칩니다. 그 사이 다른 상태로 바뀐 행은 건드리지 않습니다."""
    return update(_ATTEMPTS).where(_ATTEMPTS.c.status == AttemptStatus.FAILED.value)
