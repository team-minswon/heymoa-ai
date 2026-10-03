from collections import Counter
from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import DateTime, TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.deleted_notes import DeletedNotes, NoteDeletion
from heymoa.infrastructure.persistence.database.columns import Base, TsidColumn

__all__ = ["DeletedNoteRecord", "PgDeletedNotes"]


class DeletedNoteRecord(Base):
    """지운 노트의 표식입니다. 지운 뒤에 온 분석 요청 · 실시간 발화를 막습니다(APP-711)."""

    __tablename__ = "deleted_notes"

    note_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


_NOTE_TABLES = (
    # 시도가 진행을 FK 로 물어서 먼저 지웁니다. `transcript_unit_segments` 는 cascade 입니다.
    "live_context_attempts",
    "live_context_progress",
    "transcript_units",
    "candidate_index",
    "transcript_embeddings",
    "relation_events",
)
_NOTE_ROWS = tuple(
    text(f"DELETE FROM {table} WHERE note_id = :note_id")  # noqa: S608 — 표 이름은 상수입니다
    for table in _NOTE_TABLES
)
_RECENT = "SELECT note_id FROM deleted_notes WHERE deleted_at >= :since"
_HAS_RECENT = text(f"SELECT EXISTS ({_RECENT})")  # noqa: S608
_SWEEP_ROWS = tuple(
    text(f"DELETE FROM {table} WHERE note_id IN ({_RECENT}) RETURNING note_id")  # noqa: S608
    for table in _NOTE_TABLES
)
_SNAPSHOT_NOTE = "convert_from(snapshot, 'UTF8')::jsonb #>> '{inputs,note_id}'"
_SWEEP_RUNS = text(
    f"DELETE FROM meeting_analysis_runs WHERE accepted_at >= :since"  # noqa: S608
    f" AND {_SNAPSHOT_NOTE} IN ({_RECENT}) RETURNING {_SNAPSHOT_NOTE}"
)
_RUNS_BY_REQUEST = text("DELETE FROM meeting_analysis_runs WHERE request_id = ANY(:request_ids)")
# ponytail: 표 전체를 훑습니다. 요청 ID 가 70개를 넘어 server 가 목록을 자른 드문 판에만 탑니다.
_RUNS_BY_SNAPSHOT = text(
    f"DELETE FROM meeting_analysis_runs WHERE {_SNAPSHOT_NOTE} = :note_id"  # noqa: S608
)
_MARK = text(
    "INSERT INTO deleted_notes (note_id, deleted_at, purged_at) VALUES (:note_id, :deleted_at, now())"
    " ON CONFLICT (note_id) DO UPDATE SET purged_at = now()"
)
_TOUCH = text("UPDATE deleted_notes SET purged_at = now() WHERE note_id = :note_id")


class PgDeletedNotes(DeletedNotes):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def purge(self, deletion: NoteDeletion) -> int:
        note_id = str(deletion.note_id)
        runs = (
            (_RUNS_BY_SNAPSHOT, {"note_id": note_id})
            if deletion.analysis_request_ids is None
            else (_RUNS_BY_REQUEST, {"request_ids": list(deletion.analysis_request_ids)})
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(_MARK, {"note_id": note_id, "deleted_at": deletion.deleted_at})
            return await _delete_note_rows(session, note_id) + await _count(session, *runs)

    async def purge_if_deleted(self, note_id: Tsid) -> bool:
        """분석 실행은 다시 안 봅니다. 404 를 내는 실시간 lane 은 그 표에 쓰지 않습니다."""
        async with self._session_factory() as session, session.begin():
            marked = await session.execute(_TOUCH, {"note_id": str(note_id)})
            if not _rowcount(marked):
                return False
            await _delete_note_rows(session, str(note_id))
        return True

    async def sweep_recent(self, since: datetime) -> Mapping[Tsid, int]:
        swept: Counter[str] = Counter()
        async with self._session_factory() as session, session.begin():
            # 지운 노트가 없는 대부분의 주기에 분석 실행 본문을 풀지 않습니다.
            if not await session.scalar(_HAS_RECENT, {"since": since}):
                return {}
            for statement in (*_SWEEP_ROWS, _SWEEP_RUNS):
                result = await session.execute(statement, {"since": since})
                swept.update(note_id for (note_id,) in result)
        return {parse_tsid(note_id): rows for note_id, rows in swept.items()}


async def _delete_note_rows(session: AsyncSession, note_id: str) -> int:
    return sum([await _count(session, statement, {"note_id": note_id}) for statement in _NOTE_ROWS])


async def _count(session: AsyncSession, statement: TextClause, params: dict[str, object]) -> int:
    return _rowcount(await session.execute(statement, params))


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
