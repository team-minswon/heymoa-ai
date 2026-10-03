from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, event
from sqlalchemy.orm import Session

from heymoa.application.dto.meeting_analysis.progress import AnalysisProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.database.gateway import TransactionRunner
from heymoa.infrastructure.persistence.live.analysis_progress import PgMeetingAnalysisProgress
from heymoa.infrastructure.persistence.live.rows import (
    LiveAttemptRecord,
    LiveProgressRecord,
)
from tests.doubles.database import database_for

NOTE = Tsid(93001)
OTHER = Tsid(93002)


@pytest.fixture
def database(schema: str) -> Iterator[TransactionRunner]:
    made = database_for(schema)
    try:
        yield made
    finally:
        with Session(made.engine) as session, session.begin():
            session.execute(
                delete(LiveAttemptRecord).where(LiveAttemptRecord.note_id.in_((NOTE, OTHER)))
            )
            session.execute(
                delete(LiveProgressRecord).where(LiveProgressRecord.note_id.in_((NOTE, OTHER)))
            )
        made.engine.dispose()


async def test_진행_없음은_명시적인_빈_이력입니다(database: TransactionRunner) -> None:
    assert await PgMeetingAnalysisProgress(database).load_progress(NOTE) == AnalysisProgressDto(
        None, ()
    )


async def test_실패를_포함한_전체_이력을_한_질의로_읽습니다(database: TransactionRunner) -> None:
    _seed_history(database)
    statements: list[str] = []

    def record_statement(*args: Any) -> None:
        if "live_context" in args[2]:
            statements.append(args[2])

    event.listen(database.engine, "before_cursor_execute", record_statement)
    try:
        result = await PgMeetingAnalysisProgress(database).load_progress(NOTE)
    finally:
        event.remove(database.engine, "before_cursor_execute", record_statement)
    assert (
        len(statements),
        {item.status for item in result.attempts},
        "payload" in statements[0],
    ) == (
        1,
        {
            AttemptStatus.PROCESSED,
            AttemptStatus.FAILED,
            AttemptStatus.STARTED,
        },
        False,
    )


async def test_대기_칸의_시도는_다시_들_예정으로_읽습니다(database: TransactionRunner) -> None:
    """준비 판정이 재처리를 기다리는 구간을 알아보는 근거입니다."""
    _seed_history(database)

    result = await PgMeetingAnalysisProgress(database).load_progress(NOTE)

    assert [item.is_waiting for item in result.attempts if item.status is AttemptStatus.FAILED] == [
        True
    ]


def _seed_history(database: TransactionRunner) -> None:
    with Session(database.engine) as session, session.begin():
        session.add_all(
            [
                LiveProgressRecord(note_id=NOTE, watermark_sequence=4, boundary_sequence=4),
                LiveProgressRecord(note_id=OTHER),
            ]
        )
        session.flush()
        for index, status in enumerate(
            (AttemptStatus.PROCESSED, AttemptStatus.FAILED, AttemptStatus.STARTED),
            1,
        ):
            session.add(
                LiveAttemptRecord(
                    run_key=Tsid(94000 + index),
                    note_id=NOTE,
                    from_sequence=index,
                    to_sequence=index,
                    status=status,
                    delivery_count=1,
                    failure="x" if status is AttemptStatus.FAILED else None,
                    started_at=datetime.now(UTC),
                    next_attempt_at=datetime.now(UTC) if status is AttemptStatus.FAILED else None,
                )
            )
        session.add(
            LiveAttemptRecord(
                run_key=Tsid(94009),
                note_id=OTHER,
                from_sequence=1,
                to_sequence=1,
                status=AttemptStatus.PROCESSED,
                delivery_count=1,
                started_at=datetime.now(UTC),
            )
        )
