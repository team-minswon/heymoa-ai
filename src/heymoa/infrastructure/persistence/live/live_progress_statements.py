"""실시간 시도 진행의 SQL 문입니다."""

from datetime import datetime
from typing import Any, cast

from sqlalchemy import Select, Table, Update, and_, exists, func, select, update
from sqlalchemy.orm import aliased

from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.domain.value_objects.live_dispatch import (
    AttemptStatus,
)
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.live.records import LiveAttemptRecord, LiveProgressRecord

__all__ = [
    "OPEN",
    "WAITING",
    "ATTEMPTS",
    "build_state_query",
    "supersede_waiting_statement",
    "update_waiting_statement",
]

OPEN = fixed(LiveAttemptRecord.status, AttemptStatus.STARTED)
WAITING = fixed(LiveAttemptRecord.status, AttemptStatus.FAILED)
ATTEMPTS = cast(Table, LiveAttemptRecord.__table__)


def build_state_query(
    now: datetime,
) -> Select[tuple[LiveProgressRecord, LiveAttemptRecord, bool, datetime | None]]:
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
            and_(LiveAttemptRecord.note_id == LiveProgressRecord.note_id, OPEN),
        )
    )


def supersede_waiting_statement(attempt: AttemptDto) -> Any:
    """새 대기 칸이 덮는 옛 대기 칸을 닫습니다."""
    return (
        update(LiveAttemptRecord)
        .where(
            LiveAttemptRecord.note_id == attempt.note_id,
            LiveAttemptRecord.run_key != attempt.run_key,
            WAITING,
            LiveAttemptRecord.next_attempt_at.is_not(None),
            LiveAttemptRecord.from_sequence >= attempt.from_sequence,
            LiveAttemptRecord.to_sequence <= attempt.to_sequence,
        )
        .values(next_attempt_at=None)
    )


def update_waiting_statement() -> Update:
    """대기 칸(`FAILED`)의 행만 고칩니다. 그 사이 다른 상태로 바뀐 행은 건드리지 않습니다."""
    return update(ATTEMPTS).where(ATTEMPTS.c.status == AttemptStatus.FAILED)
