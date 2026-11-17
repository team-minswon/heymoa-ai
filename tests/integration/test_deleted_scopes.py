"""프로젝트·채팅 단위 삭제 — 실제 Postgres. 남의 프로젝트·채팅 행이 그대로인지가 절반입니다."""

import time
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.meeting_record import MeetingRecordItemDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.turn_lease import CURRENT_TURN_LEASE, TurnLease
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.deletion.deleted_notes import NoteDeletionDto
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.deletion.scope_dao import DeletedScopeDao
from heymoa.infrastructure.persistence.search import MeetingRecordDao, ProjectKnowledgeDao
from tests.doubles.assembly import FakeEmbeddings
from tests.doubles.database import database_for

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

PROJECT = parse_tsid("0K9GVJT2C4Q3A")
OTHER = parse_tsid("0K9GVJT2C4Q3B")
CHAT = parse_tsid("0K9GVJT2C4Q4A")
OTHER_CHAT = parse_tsid("0K9GVJT2C4Q4B")
ITEM = ApprovedItemDto(
    ApprovedReferenceDto(parse_tsid("0K9GVJT2C4Q3C"), 1),
    ProposalKind.DECISION,
    "지울 결정",
    True,
    None,
    None,
    None,
    (),
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def database(checkpoint_db: str) -> Iterator[TransactionRunner]:
    engine = create_engine(checkpoint_db)
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE project_knowledge_index, project_knowledge_versions, "
                "meeting_record_index, meeting_record_versions"
            )
        )
    engine.dispose()
    database = database_for(checkpoint_db)
    yield database
    database.engine.dispose()


def _run(url: str, sql: str, **params: object) -> object:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            return connection.execute(text(sql), params).scalar()
    finally:
        engine.dispose()


def _index_rows(url: str, project: object) -> object:
    sql = "SELECT count(*) FROM project_knowledge_index WHERE project_id = :id"
    return _run(url, sql, id=str(project))


def _writes(url: str, chat: object) -> object:
    return _run(url, "SELECT count(*) FROM checkpoint_writes WHERE thread_id = :id", id=str(chat))


async def test_프로젝트를_지우면_색인이_비고_늦은_쓰기와_재삭제가_무해합니다(
    database: TransactionRunner, checkpoint_db: str
) -> None:
    index = ProjectKnowledgeDao(database, FakeEmbeddings(), 64)
    scopes = DeletedScopeDao(database)
    for project in (PROJECT, OTHER):
        await index.apply_changes(project, 3, (ITEM,), ())
        await index.advance_version(project, 3)

    first = await scopes.delete_project(PROJECT)
    late = await index.apply_changes(PROJECT, 4, (ITEM,), ())
    await index.advance_version(PROJECT, 4)
    await DeletedNoteDao(database).delete_by_note(
        NoteDeletionDto(parse_tsid("0K9GVJT2C4Q2A"), datetime.now(UTC), (), PROJECT, 5)
    )
    again = await scopes.delete_project(PROJECT)

    assert (
        first,
        late,
        again,
        _index_rows(checkpoint_db, PROJECT),
        await index.find_version(PROJECT),
        await index.find_all_by_references(OTHER, (ITEM.reference,)),
        await index.find_version(OTHER),
    ) == (1, False, 0, 0, None, (ITEM,), 3)


async def test_프로젝트를_지우면_회의록_항목_색인도_비고_늦은_따라잡기가_못_씁니다(
    database: TransactionRunner, checkpoint_db: str
) -> None:
    records = MeetingRecordDao(database, FakeEmbeddings(), 64)
    scopes = DeletedScopeDao(database)
    record = MeetingRecordItemDto(
        parse_tsid("0K9GVJT2C4Q2A"), parse_tsid("0K9GVJT2C4Q3D"), 1, "회의록에만 남긴 결정"
    )
    for project in (PROJECT, OTHER):
        await records.apply_changes(project, 3, (record,))
        await records.advance_version(project, 3)

    deleted = await scopes.delete_project(PROJECT)
    late = await records.apply_changes(PROJECT, 4, (record,))
    await records.advance_version(PROJECT, 4)

    rows = "SELECT count(*) FROM meeting_record_index WHERE project_id = :id"
    assert (
        deleted,
        late,
        _run(checkpoint_db, rows, id=str(PROJECT)),
        await records.find_version(PROJECT),
        _run(checkpoint_db, rows, id=str(OTHER)),
        await records.find_version(OTHER),
    ) == (1, False, 0, None, 1, 3)


async def test_채팅을_지우면_체크포인트가_비고_돌던_턴과_새_턴이_못_씁니다(
    database: TransactionRunner, checkpoint_db: str
) -> None:
    saver = PgCheckpointSaver(database)
    fence = PgTurnFence(database)
    running = TurnLease(str(CHAT), "turn", "running", time.monotonic() + 10)
    other = TurnLease(str(OTHER_CHAT), "turn", "other", time.monotonic() + 10)
    for lease in (running, other):
        await fence.claim(lease)
        await _write(saver, lease, "대화 원문")

    first = await DeletedScopeDao(database).delete_chat(CHAT)
    with pytest.raises(DomainError):
        await _write(saver, running, "늦은 쓰기")
    with pytest.raises(DomainError):
        await fence.claim(TurnLease(str(CHAT), "late-turn", "late", time.monotonic() + 10))
    again = await DeletedScopeDao(database).delete_chat(CHAT)

    assert (
        first > 0,
        again,
        _writes(checkpoint_db, CHAT),
        _run(checkpoint_db, "SELECT token FROM chat_turn_fences WHERE chat_id = :id", id=str(CHAT)),
        _writes(checkpoint_db, OTHER_CHAT),
    ) == (True, 0, 0, "deleted", 1)


async def _write(saver: PgCheckpointSaver, lease: TurnLease, value: str) -> None:
    context = CURRENT_TURN_LEASE.set(lease)
    try:
        await saver.aput_writes(
            {
                "configurable": {
                    "thread_id": lease.chat_id,
                    "checkpoint_ns": "",
                    "checkpoint_id": "cp",
                }
            },
            [("log", value)],
            "task",
        )
    finally:
        CURRENT_TURN_LEASE.reset(context)
