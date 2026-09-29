from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.deleted_notes import DeletedNotes, NoteDeletion

__all__ = ["PgDeletedNotes"]

_NOTE_ROWS = (
    # 시도가 진행을 FK 로 물어서 먼저 지웁니다. `transcript_unit_segments` 는 cascade 입니다.
    text("DELETE FROM live_context_attempts WHERE note_id = :note_id"),
    text("DELETE FROM live_context_progress WHERE note_id = :note_id"),
    text("DELETE FROM transcript_units WHERE note_id = :note_id"),
    text("DELETE FROM candidate_index WHERE note_id = :note_id"),
    text("DELETE FROM transcript_embeddings WHERE note_id = :note_id"),
)
_RUNS_BY_REQUEST = text("DELETE FROM meeting_analysis_runs WHERE request_id = ANY(:request_ids)")
# ponytail: 표 전체를 훑습니다. 요청 ID 가 70개를 넘어 server 가 목록을 자른 드문 판에만 탑니다.
_RUNS_BY_SNAPSHOT = text(
    "DELETE FROM meeting_analysis_runs"
    " WHERE convert_from(snapshot, 'UTF8')::jsonb #>> '{inputs,note_id}' = :note_id"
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


async def _delete_note_rows(session: AsyncSession, note_id: str) -> int:
    return sum([await _count(session, statement, {"note_id": note_id}) for statement in _NOTE_ROWS])


async def _count(session: AsyncSession, statement: TextClause, params: dict[str, object]) -> int:
    return _rowcount(await session.execute(statement, params))


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
