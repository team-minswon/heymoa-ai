"""회의마다 실시간 lane 의 진행(워터마크 · 경계 · lane)과 시도 로그입니다."""

# 진행 행과 시도 로그를 같은 트랜잭션 규칙으로 함께 고치는 저장소라 250줄을 넘어도 한 파일에 둡니다.
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, cast

from sqlalchemy import Select, Table, Update, and_, bindparam, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from heymoa.application.dto.live.dispatch import AttemptDto, LiveNoteStateDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.domain.value_objects.live_dispatch import (
    UNDELIVERED_FAILURES,
    AttemptStatus,
    LaneStatus,
    next_watermark,
)
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.live.records import LiveAttemptRecord, LiveProgressRecord
from heymoa.infrastructure.persistence.live.statements import (
    boundary_upsert_statement,
    ensure_progress_statement,
    lane_upsert_statement,
    open_attempt_statement,
)

__all__ = ["LiveProgressDao"]

_OPEN = fixed(LiveAttemptRecord.status, AttemptStatus.STARTED)
_WAITING = fixed(LiveAttemptRecord.status, AttemptStatus.FAILED)
_ATTEMPTS = cast(Table, LiveAttemptRecord.__table__)


@component
class LiveProgressDao(BaseDao, LiveProgressRepository):
    def __init__(
        self,
        database: Annotated[TransactionRunner, Inject],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        super().__init__(database)
        self._clock = clock

    @transactional(READ_ONLY)
    def find_by_note_id(self, note_id: Tsid) -> LiveProgressDto | None:
        record = current_session().get(LiveProgressRecord, note_id)
        return None if record is None else record.to_progress()

    @transactional(READ_ONLY)
    def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
        statement = (
            _state_query(self._clock())
            .where(LiveProgressRecord.note_id == note_id)
            .order_by(LiveAttemptRecord.started_at)
            .limit(1)
        )
        row = current_session().execute(statement).first()
        return LiveNoteStateDto(None, None) if row is None else _to_state(*row)

    @transactional(READ_ONLY)
    def find_states_by_note_ids(self, note_ids: Sequence[Tsid]) -> dict[Tsid, LiveNoteStateDto]:
        """열린 시도는 회의마다 하나뿐이라(`ix_live_context_attempts_open`) 한 줄씩 옵니다."""
        if not note_ids:
            return {}
        statement = _state_query(self._clock()).where(LiveProgressRecord.note_id.in_(note_ids))
        rows = current_session().execute(statement).all()
        return {row[0].note_id: _to_state(*row) for row in rows}

    @transactional(READ_ONLY)
    def find_pending_note_ids(self) -> tuple[Tsid, ...]:
        """아직 밀린 회의입니다. **둘을 합집합으로 뽑습니다.**

        하나로 `OR` 하면 어느 쪽 부분 색인도 못 씁니다. 갈라 두면 각 갈래가 자기 색인을
        씁니다: 밀린 진행은 `ix_live_context_progress_pending`, 열린 시도는
        `ix_live_context_attempts_open`, 대기 칸은 `ix_live_context_attempts_waiting`.
        끝난 회의도 다시 들 때가 된 대기 칸이 있으면 듭니다 — 재처리는 회의가 끝난 뒤에 주로
        돕니다. 때가 안 된 대기 칸은 안 들어서 끝난 회의를 매 tick 훑지 않습니다.
        """
        active = fixed(LiveProgressRecord.lane_status, LaneStatus.ACTIVE)
        behind = select(LiveProgressRecord.note_id).where(
            active,
            or_(
                LiveProgressRecord.boundary_sequence.is_(None),
                LiveProgressRecord.watermark_sequence < LiveProgressRecord.boundary_sequence,
            ),
        )
        joined = select(LiveProgressRecord.note_id).join(
            LiveAttemptRecord, LiveAttemptRecord.note_id == LiveProgressRecord.note_id
        )
        open_attempts = joined.where(active, _OPEN)
        waiting = joined.where(active, _WAITING, LiveAttemptRecord.next_attempt_at <= self._clock())
        statement = behind.union(open_attempts, waiting).order_by(LiveProgressRecord.note_id)
        return tuple(current_session().scalars(statement).all())

    @transactional()
    def update_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgressDto:
        if boundary_sequence < 0:
            raise ValueError("종료 경계는 음수일 수 없습니다")
        statement = boundary_upsert_statement(note_id, boundary_sequence)
        record = current_session().scalars(statement).one_or_none()
        if record is None:
            raise ValueError("종료 경계는 저장한 뒤 바꿀 수 없습니다")
        return record.to_progress()

    @transactional()
    def update_lane_blocked(
        self, note_id: Tsid, *, status: LaneStatus, failure: str
    ) -> LiveProgressDto:
        if status is LaneStatus.ACTIVE or not failure:
            raise ValueError("차단 상태와 실패 원인이 필요합니다")
        statement = lane_upsert_statement(note_id, status, failure)
        return current_session().scalars(statement).one().to_progress()

    @transactional()
    def update_lane_active(self, note_id: Tsid) -> LiveProgressDto:
        record = current_session().scalar(
            select(LiveProgressRecord)
            .where(LiveProgressRecord.note_id == note_id)
            .with_for_update()
        )
        if record is None:
            raise ValueError("저장된 lane을 찾을 수 없습니다")
        record.lane_status = LaneStatus.ACTIVE
        record.lane_failure = None
        return record.to_progress()

    @transactional()
    def update_lane_idle(self, note_id: Tsid, watermark_sequence: int, failure: str) -> bool:
        progress = LiveProgressRecord
        stopped = current_session().scalar(
            update(progress)
            .where(
                progress.note_id == note_id,
                progress.lane_status == LaneStatus.ACTIVE,
                progress.watermark_sequence == watermark_sequence,
                progress.boundary_sequence.is_(None),
            )
            .values(lane_status=LaneStatus.STOPPED_IDLE, lane_failure=failure)
            .returning(progress.note_id)
        )
        return stopped is not None

    @transactional()
    def update_auth_blocked_lanes_active(self) -> tuple[Tsid, ...]:
        statement = (
            update(LiveProgressRecord)
            .where(LiveProgressRecord.lane_status == LaneStatus.BLOCKED_AUTH)
            .values(lane_status=LaneStatus.ACTIVE, lane_failure=None)
            .returning(LiveProgressRecord.note_id)
        )
        return tuple(current_session().scalars(statement).all())

    @transactional(READ_ONLY)
    def count_deliveries_by_note_id(self, note_id: Tsid, from_sequence: int) -> int:
        statement = select(func.count()).where(
            LiveAttemptRecord.note_id == note_id,
            LiveAttemptRecord.from_sequence == from_sequence,
            or_(
                LiveAttemptRecord.failure.is_(None),
                LiveAttemptRecord.failure.not_in(UNDELIVERED_FAILURES),
            ),
        )
        return int(current_session().scalar(statement) or 0)

    @transactional(READ_ONLY)
    def find_processed_ranges_by_note_id(self, note_id: Tsid) -> tuple[tuple[int, int], ...]:
        statement = (
            select(LiveAttemptRecord.from_sequence, LiveAttemptRecord.to_sequence)
            .where(
                LiveAttemptRecord.note_id == note_id,
                LiveAttemptRecord.status == AttemptStatus.PROCESSED,
            )
            .order_by(LiveAttemptRecord.from_sequence)
        )
        return tuple((start, end) for start, end in current_session().execute(statement))

    @transactional(READ_ONLY)
    def find_waiting_attempts(self, note_id: Tsid, now: datetime) -> tuple[AttemptDto, ...]:
        statement = (
            select(LiveAttemptRecord)
            .where(
                LiveAttemptRecord.note_id == note_id,
                _WAITING,
                LiveAttemptRecord.next_attempt_at <= now,
            )
            .order_by(LiveAttemptRecord.from_sequence)
        )
        return tuple(record.to_attempt() for record in current_session().scalars(statement))

    @transactional()
    def update_relayed_attempts(
        self, at: datetime, resolved: Sequence[Tsid], relayed: Mapping[Tsid, datetime]
    ) -> None:
        session = current_session()
        if resolved:
            session.execute(
                _update_waiting().where(_ATTEMPTS.c.run_key.in_(resolved)),
                {"next_attempt_at": None},
            )
        if relayed:
            session.execute(
                _update_waiting()
                .where(_ATTEMPTS.c.run_key == bindparam("key"))
                .values(relayed_at=at, next_attempt_at=bindparam("retry_at")),
                [{"key": key, "retry_at": retry_at} for key, retry_at in relayed.items()],
            )

    @transactional()
    def update_waiting_attempts_due(
        self, note_id: Tsid, at: datetime, span: tuple[int, int] | None = None
    ) -> tuple[AttemptDto, ...]:
        attempt = LiveAttemptRecord
        statement = (
            update(attempt)
            .where(attempt.note_id == note_id, _WAITING, attempt.next_attempt_at.is_not(None))
            .values(next_attempt_at=at)
            .returning(attempt)
        )
        if span is not None:
            start, end = span
            statement = statement.where(attempt.from_sequence <= end, attempt.to_sequence >= start)
        pulled = (record.to_attempt() for record in current_session().scalars(statement))
        return tuple(sorted(pulled, key=lambda a: a.from_sequence))

    @transactional()
    def save_started_attempt(self, attempt: AttemptDto) -> bool:
        if attempt.status is not AttemptStatus.STARTED:
            raise ValueError("STARTED 시도만 세울 수 있습니다")
        session = current_session()
        session.execute(ensure_progress_statement(attempt.note_id))
        return session.scalar(open_attempt_statement(attempt, self._clock())) is not None

    @transactional()
    def update_attempt_processed(self, attempt: AttemptDto) -> None:
        if attempt.status is not AttemptStatus.PROCESSED:
            raise ValueError("PROCESSED 시도만 기록할 수 있습니다")
        record, progress = _lock_open(current_session(), attempt)
        now = self._clock()
        _close(record, attempt, now)
        progress.processed_at = now
        progress.watermark_sequence = next_watermark(
            progress.watermark_sequence, progress.boundary_sequence, attempt.to_sequence
        )

    @transactional()
    def update_attempt_failed(self, attempt: AttemptDto, *, advance_watermark: bool) -> None:
        if attempt.status is not AttemptStatus.FAILED:
            raise ValueError("FAILED 시도만 기록할 수 있습니다")
        session = current_session()
        record, progress = _lock_open(session, attempt)
        _close(record, attempt, self._clock())
        record.next_attempt_at = attempt.next_attempt_at
        if attempt.next_attempt_at is not None:
            session.execute(_supersede_waiting(attempt))
        if advance_watermark:
            progress.watermark_sequence = next_watermark(
                progress.watermark_sequence, progress.boundary_sequence, attempt.to_sequence
            )


def _state_query(
    now: datetime,
) -> Select[tuple[LiveProgressRecord, LiveAttemptRecord, bool, datetime | None]]:
    # 시도는 progress 를 먼저 세운 뒤에만 생기므로 progress 를 왼쪽에 두고 한 번에 읽습니다.
    # 대기 칸은 `ix_live_context_attempts_waiting` 부분 색인으로 봅니다.
    waiting = aliased(LiveAttemptRecord)
    of_note = (
        waiting.note_id == LiveProgressRecord.note_id,
        fixed(waiting.status, AttemptStatus.FAILED),
    )
    waiting_due = exists().where(*of_note, waiting.next_attempt_at <= now)
    next_waiting_at = select(func.min(waiting.next_attempt_at)).where(*of_note).scalar_subquery()
    return (
        select(
            LiveProgressRecord,
            LiveAttemptRecord,
            waiting_due.label("waiting_due"),
            next_waiting_at.label("next_waiting_at"),
        )
        .select_from(LiveProgressRecord)
        .outerjoin(
            LiveAttemptRecord,
            and_(LiveAttemptRecord.note_id == LiveProgressRecord.note_id, _OPEN),
        )
    )


def _to_state(
    progress: LiveProgressRecord,
    attempt: LiveAttemptRecord | None,
    waiting_due: bool,
    next_waiting_at: datetime | None,
) -> LiveNoteStateDto:
    return LiveNoteStateDto(
        progress.to_progress(),
        None if attempt is None else attempt.to_attempt(),
        waiting_due,
        next_waiting_at,
    )


def _supersede_waiting(attempt: AttemptDto) -> Any:
    """새 대기 칸이 덮는 옛 대기 칸을 닫습니다. 같은 구간이 두 줄로 relay 되지 않게 합니다."""
    return (
        update(LiveAttemptRecord)
        .where(
            LiveAttemptRecord.note_id == attempt.note_id,
            LiveAttemptRecord.run_key != attempt.run_key,
            _WAITING,
            LiveAttemptRecord.next_attempt_at.is_not(None),
            LiveAttemptRecord.from_sequence >= attempt.from_sequence,
            LiveAttemptRecord.to_sequence <= attempt.to_sequence,
        )
        .values(next_attempt_at=None)
    )


def _lock_open(
    session: Session, attempt: AttemptDto
) -> tuple[LiveAttemptRecord, LiveProgressRecord]:
    """열린 시도 행과 진행 행을 같이 잠급니다. 이미 닫힌 행은 다시 안 닫습니다."""
    record = session.scalar(
        select(LiveAttemptRecord)
        .where(LiveAttemptRecord.run_key == attempt.run_key)
        .with_for_update()
    )
    if record is None or record.note_id != attempt.note_id:
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    if record.status is not AttemptStatus.STARTED:
        raise ValueError("닫힌 attempt의 결과는 바꿀 수 없습니다")
    progress = session.scalar(
        select(LiveProgressRecord)
        .where(LiveProgressRecord.note_id == attempt.note_id)
        .with_for_update()
    )
    if progress is None:
        raise ValueError("저장된 진행 상태를 찾을 수 없습니다")
    return record, progress


def _close(record: LiveAttemptRecord, attempt: AttemptDto, now: datetime) -> None:
    record.status = attempt.status
    record.failure = attempt.failure
    record.record = attempt.record
    record.finished_at = now


def _update_waiting() -> Update:
    """대기 칸(`FAILED`)의 행만 고칩니다. 그 사이 다른 상태로 바뀐 행은 건드리지 않습니다."""
    # 여러 행을 한 번에 보내는 문장이라 값을 박아 넣을 수 없습니다. 실행 키(기본 키)로 찾습니다.
    return update(_ATTEMPTS).where(_ATTEMPTS.c.status == AttemptStatus.FAILED)
