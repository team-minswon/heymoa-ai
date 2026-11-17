"""삭제 이벤트가 지운 색인을 지연 쓰기가 되살리지 않는지 확인합니다."""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from threading import Event
from time import monotonic
from typing import Any

import anyio
import pytest
from sqlalchemy import create_engine, event, text

from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.search.transcript_units import BatchUnitDto
from heymoa.application.services.note_deletion import NoteDeletedHandler
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.transcript.segment import TranscriptSegmentVo
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.search import (
    ProposalIndexDao,
    TranscriptIndexDao,
    TranscriptUnitDao,
)
from heymoa.infrastructure.workers.queue_events import parse_note_deleted, subscribe
from tests.doubles.database import database_for

NOTE = parse_tsid("0K9GVJT2C4Q3A")
OTHER = parse_tsid("0K9GVJT2C4Q3B")
_TABLES = ("transcript_units", "candidate_index", "agenda_index", "agenda_settle_progress")


class _Embeddings:
    model = "fixed-embedding"
    arrived: asyncio.Event | None = None
    release: asyncio.Event | None = None

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.arrived is not None and self.release is not None:
            self.arrived.set()
            await self.release.wait()
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, query: str) -> list[float]:
        return [0.1] * 1536


@dataclass
class _Storage:
    database: TransactionRunner
    embeddings: _Embeddings

    async def write(self, kind: str, note_id: Tsid) -> None:
        if kind == "transcript":
            chunk = TranscriptUnitVo((TranscriptSegmentVo(note_id, "전사", 0, 1),))
            await TranscriptIndexDao(self.database, self.embeddings).replace_all(
                str(note_id), [chunk]
            )
        elif kind == "agenda":
            agenda = AgendaDto(note_id, None, "안건", False, ())
            await AgendaIndexDao(self.database, self.embeddings).save_titles(
                note_id, NoteAgendasDto(1, (agenda,))
            )
        elif kind == "proposal":
            proposal = ProposalDto(note_id, 1, ProposalKind.DECISION, "결정", False, 1, 1)
            index = ProposalIndexDao(self.database, self.embeddings, 1)
            await index.upsert_all(note_id, [proposal])
            await index.update_embeddings(note_id, 10)
        else:
            unit = BatchUnitDto(
                note_id, str(note_id), 1, 1, (UtteranceDto(note_id, 1, "발화", 0),), 0
            )
            await TranscriptUnitDao(self.database).save_batch(unit)

    async def delete(self) -> None:
        await subscribe(parse_note_deleted, NoteDeletedHandler(DeletedNoteDao(self.database)))(
            {"noteId": str(NOTE), "deletedAt": "2026-10-19T00:00:00Z"}
        )

    def counts(self, note_id: Tsid) -> dict[str, int]:
        with self.database.engine.connect() as connection:
            return {
                table: connection.execute(
                    text(f"SELECT count(*) FROM {table} WHERE note_id = :note"),  # noqa: S608
                    {"note": str(note_id)},
                ).scalar_one()
                for table in _TABLES
            }


@pytest.fixture
def storage(schema: str) -> Iterator[_Storage]:
    engine = create_engine(schema)

    def clear() -> None:
        with engine.begin() as connection:
            for table in (*_TABLES, "deleted_notes"):
                connection.execute(
                    text(f"DELETE FROM {table} WHERE note_id IN (:note, :other)"),  # noqa: S608
                    {"note": str(NOTE), "other": str(OTHER)},
                )

    clear()
    database = database_for(schema)
    try:
        yield _Storage(database, _Embeddings())
    finally:
        clear()
        database.engine.dispose()
        engine.dispose()


@pytest.mark.parametrize("kind", ["transcript", "agenda", "proposal", "batch"])
async def test_삭제_이벤트_후_지연_색인_쓰기와_재임베딩을_차단합니다(
    storage: _Storage, kind: str
) -> None:
    await storage.write(kind, NOTE)
    await storage.write(kind, OTHER)
    before = storage.counts(OTHER)
    assert sum(storage.counts(NOTE).values()) > 0

    await storage.delete()
    await storage.write(kind, NOTE)

    assert storage.counts(NOTE) == dict.fromkeys(_TABLES, 0)
    assert storage.counts(OTHER) == before


async def _wait_for_note_lock(database: TransactionRunner) -> bool:
    deadline = monotonic() + 3
    while monotonic() < deadline:
        with database.engine.connect() as connection:
            waiting = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND NOT granted "
                    "AND database=(SELECT oid FROM pg_database WHERE datname=current_database()) "
                    "AND objid=(hashtext(:note)::bigint & 4294967295)::oid"
                ),
                {"note": str(NOTE)},
            )
        if waiting:
            return True
        await anyio.sleep(0.01)
    return False


@pytest.mark.parametrize("kind", ["transcript", "agenda", "proposal", "batch"])
@pytest.mark.parametrize("first", ["write", "delete"])
async def test_삭제와_색인_저장의_실제_잠금_대기는_삭제_행을_남기지_않습니다(
    storage: _Storage,
    kind: str,
    first: str,
) -> None:
    """같은 장벽의 진입·잠금 대기·해제를 함께 확인하므로 한 검사에 둡니다."""
    table = {
        "transcript": "transcript_units",
        "agenda": "agenda_index",
        "proposal": "candidate_index",
        "batch": "transcript_units",
    }[kind]
    statement = f"INSERT INTO {table}" if first == "write" else "INSERT INTO deleted_notes"
    paused, release = Event(), Event()

    def pause(*args: Any) -> None:
        if args[2].startswith(statement):
            paused.set()
            if not release.wait(10):
                raise TimeoutError("삭제·색인 경합 검사 장벽을 풀지 않았습니다")

    async def write() -> None:
        await storage.write(kind, NOTE)

    event.listen(storage.database.engine, "before_cursor_execute", pause)
    try:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(write if first == "write" else storage.delete)
            reached = await anyio.to_thread.run_sync(lambda: paused.wait(3))
            tasks.start_soon(storage.delete if first == "write" else write)
            try:
                blocked = await _wait_for_note_lock(storage.database)
            finally:
                release.set()
    finally:
        release.set()
        event.remove(storage.database.engine, "before_cursor_execute", pause)

    assert (reached, blocked, storage.counts(NOTE)) == (True, True, dict.fromkeys(_TABLES, 0))


@pytest.mark.parametrize("kind", ["transcript", "agenda"])
async def test_임베딩_응답을_기다리는_사이_삭제해도_다시_저장하지_않습니다(
    storage: _Storage, kind: str
) -> None:
    storage.embeddings.arrived = asyncio.Event()
    storage.embeddings.release = asyncio.Event()
    with anyio.fail_after(5):
        async with anyio.create_task_group() as group:
            group.start_soon(storage.write, kind, NOTE)
            await storage.embeddings.arrived.wait()
            await storage.delete()
            storage.embeddings.release.set()

    assert storage.counts(NOTE) == dict.fromkeys(_TABLES, 0)
