from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.meeting_analysis.progress import AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live.analysis_progress import PgMeetingAnalysisProgress
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)
from tests.factories.policies import BUDGET, POOL

NOTE = str(Tsid(93001))
OTHER = str(Tsid(93002))


@pytest.fixture
async def factory(schema: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(schema, POOL, BUDGET)
    sessions = create_session_factory(engine)
    try:
        yield sessions
    finally:
        async with sessions() as session, session.begin():
            await session.execute(
                delete(LiveContextAttemptRecord).where(
                    LiveContextAttemptRecord.note_id.in_((NOTE, OTHER))
                )
            )
            await session.execute(
                delete(LiveContextProgressRecord).where(
                    LiveContextProgressRecord.note_id.in_((NOTE, OTHER))
                )
            )
        await engine.dispose()


async def test_진행_없음은_명시적인_빈_이력입니다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    assert await PgMeetingAnalysisProgress(factory).load_progress(Tsid(93001)) == AnalysisProgress(
        None, ()
    )


async def test_실패를_포함한_전체_이력을_한_질의로_읽습니다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    await _seed_history(factory)
    statements: list[str] = []
    engine = factory.kw["bind"]

    def record_statement(*args: Any) -> None:
        statements.append(args[2])

    event.listen(engine.sync_engine, "before_cursor_execute", record_statement)
    try:
        result = await PgMeetingAnalysisProgress(factory).load_progress(Tsid(93001))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record_statement)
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


async def test_대기_칸의_시도는_다시_들_예정으로_읽습니다(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """준비 판정이 재처리를 기다리는 구간을 알아보는 근거입니다."""
    await _seed_history(factory)

    result = await PgMeetingAnalysisProgress(factory).load_progress(Tsid(93001))

    assert [item.is_waiting for item in result.attempts if item.status is AttemptStatus.FAILED] == [
        True
    ]


async def _seed_history(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session, session.begin():
        session.add_all(
            [
                LiveContextProgressRecord(note_id=NOTE, watermark_sequence=4, boundary_sequence=4),
                LiveContextProgressRecord(note_id=OTHER),
            ]
        )
        await session.flush()
        for index, status in enumerate(
            (AttemptStatus.PROCESSED, AttemptStatus.FAILED, AttemptStatus.STARTED),
            1,
        ):
            session.add(
                LiveContextAttemptRecord(
                    run_key=str(Tsid(94000 + index)),
                    note_id=NOTE,
                    from_sequence=index,
                    to_sequence=index,
                    status=status.value,
                    delivery_count=1,
                    failure="x" if status is AttemptStatus.FAILED else None,
                    started_at=datetime.now(UTC),
                    next_attempt_at=datetime.now(UTC) if status is AttemptStatus.FAILED else None,
                )
            )
        session.add(
            LiveContextAttemptRecord(
                run_key=str(Tsid(94009)),
                note_id=OTHER,
                from_sequence=1,
                to_sequence=1,
                status=AttemptStatus.PROCESSED.value,
                delivery_count=1,
                started_at=datetime.now(UTC),
            )
        )
