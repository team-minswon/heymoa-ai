"""삭제 경합 시험의 실제 DB와 최소 분석 입력입니다."""

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, SourceReadDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import PriorNoteDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.deletion.deleted_notes import NoteDeletionDto
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from tests.doubles.database import database_for

NOTE, SURVIVOR, UNRELATED = Tsid(3001), Tsid(3002), Tsid(3003)
DELETED_AT = datetime(2026, 10, 19, tzinfo=UTC)


def deletion(ids: tuple[str, ...] | None = ()) -> NoteDeletionDto:
    return NoteDeletionDto(NOTE, DELETED_AT, ids)


def job(owner: Tsid, request: int, priors: tuple[Tsid, ...] = ()) -> MeetingAnalysisJobDto:
    inputs = MeetingInputDto(
        owner,
        Tsid(4000),
        SourceReadDto(0, True, True, ()),
        (),
        (),
        (),
        date(2026, 10, 19),
        0,
        (),
        (),
        tuple(PriorNoteDto(note, DELETED_AT, (), (), ()) for note in priors),
    )
    return MeetingAnalysisJobDto(
        Tsid(request),
        Tsid(request + 10000),
        inputs,
        f"input-{request}",
        frozenset({AnalysisRegion.RELATIONS}),
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


def remaining(database: TransactionRunner) -> set[str]:
    with database.engine.connect() as connection:
        return set(connection.scalars(text("SELECT request_id FROM meeting_analysis_runs")))


@pytest.fixture
def snapshot_database(schema: str) -> Iterator[TransactionRunner]:
    engine = create_engine(schema)
    statement = text(
        "TRUNCATE meeting_analysis_runs, deleted_notes, project_knowledge_index, project_knowledge_versions"
    )
    with engine.begin() as connection:
        connection.execute(statement)
    database = database_for(schema)
    try:
        yield database
    finally:
        database.engine.dispose()
        with engine.begin() as connection:
            connection.execute(statement)
        engine.dispose()
