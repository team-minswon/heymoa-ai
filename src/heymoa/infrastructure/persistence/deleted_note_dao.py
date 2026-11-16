from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Select,
    String,
    cast,
    delete,
    exists,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH, insert
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.deleted_notes import DeletedNoteRepository, NoteDeletionDto
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.agendas.records import (
    AgendaIndexRecord,
    AgendaSettleProgressRecord,
)
from heymoa.infrastructure.persistence.checkpoints.records import (
    CheckpointBlobRecord,
    CheckpointRecord,
    CheckpointWriteRecord,
)
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import Base
from heymoa.infrastructure.persistence.database.transaction import current_session
from heymoa.infrastructure.persistence.deleted_note_record import DeletedNoteRecord
from heymoa.infrastructure.persistence.live.records import (
    LiveAttemptRecord,
    LiveProgressRecord,
    RelationEventRecord,
)
from heymoa.infrastructure.persistence.runs.records import MeetingRunRecord
from heymoa.infrastructure.persistence.search.note_lock import lock_note
from heymoa.infrastructure.persistence.search.records import (
    ProposalIndexRecord,
    TranscriptUnitRecord,
)
from heymoa.infrastructure.persistence.search.records.meeting_record_item import (
    MeetingRecordItemRecord,
)
from heymoa.infrastructure.persistence.search.records.project_knowledge_item import (
    ProjectKnowledgeItemRecord,
    ProjectKnowledgeVersionRecord,
)

__all__ = ["DeletedNoteRecord", "DeletedNoteDao"]


class _TranscriptEmbeddingRecord(Base):
    """옛 전사 임베딩 표입니다. 되돌린 옛 앱이 쓰는 동안 지울 때 같이 지우려고 두 칸만 맵니다."""

    __tablename__ = "transcript_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    note_id: Mapped[str] = mapped_column(String(32))


_NOTE_RECORDS: tuple[Any, ...] = (
    # 시도가 진행을 FK 로 물어서 먼저 지웁니다. `transcript_unit_segments` 는 cascade 입니다.
    LiveAttemptRecord,
    LiveProgressRecord,
    TranscriptUnitRecord,
    ProposalIndexRecord,
    _TranscriptEmbeddingRecord,
    RelationEventRecord,
    AgendaIndexRecord,
    AgendaSettleProgressRecord,
    MeetingRecordItemRecord,
)

_CHECKPOINT_RECORDS: tuple[Any, ...] = (
    CheckpointWriteRecord,
    CheckpointBlobRecord,
    CheckpointRecord,
)
_LINK_THREADS = ("agenda", "relation")

_THREADS_PER_DELETE = 10_000
"""한 delete 에 싣는 thread id 수입니다. PostgreSQL 바인딩 상한(65,535) 아래로 둡니다."""
"""회의 중 연결 thread 의 이름입니다(`agent/live/link/threads.py` 의 thread id 접미사)."""

_RUN = MeetingRunRecord
_UNSYNCED = {"synchronize_session": False}
"""지우기만 합니다. 세션에 든 객체가 없어 기본 키를 되읽을 이유가 없습니다."""
_SNAPSHOT = func.convert_from(_RUN.snapshot, "UTF8").cast(JSONB)
_SNAPSHOT_NOTE = _SNAPSHOT[("inputs", "note_id")].astext
"""분석 실행 보관본 안의 회의 id 입니다. 실행 표에는 회의 칸이 따로 없습니다."""


@component
class DeletedNoteDao(BaseDao, DeletedNoteRepository):
    @transactional()
    def delete_by_note(self, deletion: NoteDeletionDto) -> int:
        session = current_session()
        lock_note(str(deletion.note_id))
        statement = insert(DeletedNoteRecord).values(
            note_id=deletion.note_id, deleted_at=deletion.deleted_at, purged_at=func.now()
        )
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[DeletedNoteRecord.note_id], set_={"purged_at": func.now()}
            )
        )
        if deletion.analysis_request_ids is None:
            # ponytail: 표 전체를 훑습니다. 요청 ID 가 70개를 넘어 server 가 목록을 자른 드문 판에만 탑니다.
            runs: ColumnElement[bool] = _SNAPSHOT_NOTE == str(deletion.note_id)
        else:
            runs = _RUN.request_id.in_(deletion.analysis_request_ids)
        runs = or_(runs, _snapshot_mentions(str(deletion.note_id)))
        return (
            _invalidate_project(deletion)
            + _delete_note_rows(deletion.note_id)
            + _rowcount(session.execute(delete(_RUN).where(runs), execution_options=_UNSYNCED))
        )

    @transactional()
    def delete_if_marked(self, note_id: Tsid) -> bool:
        """분석 실행은 다시 안 봅니다. 404 를 내는 실시간 lane 은 그 표에 쓰지 않습니다."""
        touched = current_session().execute(
            update(DeletedNoteRecord)
            .where(DeletedNoteRecord.note_id == note_id)
            .values(purged_at=func.now())
        )
        if not _rowcount(touched):
            return False
        _delete_note_rows(note_id)
        return True

    @transactional()
    def delete_recently_marked(self, since: datetime) -> Mapping[Tsid, int]:
        session = current_session()
        recent = _recent(since)
        # 지운 노트가 없는 대부분의 주기에 분석 실행 본문을 풀지 않습니다.
        if not session.scalar(select(exists(recent))):
            return {}
        swept: Counter[str] = Counter()
        for record in _NOTE_RECORDS:
            deleted = delete(record).where(record.note_id.in_(recent)).returning(record.note_id)
            swept.update(
                str(note_id) for note_id in session.scalars(deleted, execution_options=_UNSYNCED)
            )
        runs = (
            delete(_RUN)
            .where(
                _RUN.accepted_at >= since,
                exists(
                    select(DeletedNoteRecord.note_id).where(
                        DeletedNoteRecord.deleted_at >= since,
                        _snapshot_mentions(cast(DeletedNoteRecord.note_id, String)),
                    )
                ),
            )
            .returning(_SNAPSHOT_NOTE)
        )
        swept.update(session.scalars(runs, execution_options=_UNSYNCED))
        swept.update(_delete_link_threads([str(note_id) for note_id in session.scalars(recent)]))
        return {parse_tsid(note_id): rows for note_id, rows in swept.items() if rows}


def _snapshot_mentions(note_id: str | ColumnElement[str]) -> ColumnElement[bool]:
    return or_(
        _SNAPSHOT_NOTE == note_id,
        func.jsonb_path_exists(
            _SNAPSHOT,
            cast("$.inputs.prior_notes[*] ? (@.note_id == $deleted)", JSONPATH),
            func.jsonb_build_object("deleted", note_id),
        ),
    )


def _invalidate_project(deletion: NoteDeletionDto) -> int:
    """삭제보다 옛 판의 색인만 비우고, 늦게 돌아온 갱신도 그 판을 다시 쓰지 못하게 합니다."""
    if deletion.project_id is None or deletion.project_approval_version is None:
        return 0
    version = ProjectKnowledgeVersionRecord
    statement = insert(version).values(
        project_id=str(deletion.project_id),
        approval_version=None,
        replacing_version=deletion.project_approval_version,
    )
    invalidated = current_session().scalar(
        statement.on_conflict_do_update(
            index_elements=[version.project_id],
            set_={
                "approval_version": None,
                "replacing_version": statement.excluded.replacing_version,
            },
            where=version.replacing_version < statement.excluded.replacing_version,
        ).returning(version.project_id)
    )
    if invalidated is None:
        # 삭제 뒤 판을 읽은 갱신은 서버의 삭제 변경분을 받습니다. 이미 쓴 페이지를 지우지 않습니다.
        return 0
    return _rowcount(
        current_session().execute(
            delete(ProjectKnowledgeItemRecord).where(
                ProjectKnowledgeItemRecord.project_id == str(deletion.project_id)
            ),
            execution_options=_UNSYNCED,
        )
    )


def _recent(since: datetime) -> Select[tuple[Tsid]]:
    return select(DeletedNoteRecord.note_id).where(DeletedNoteRecord.deleted_at >= since)


def _delete_note_rows(note_id: Tsid) -> int:
    session = current_session()
    rows = sum(
        _rowcount(
            session.execute(
                delete(record).where(record.note_id == str(note_id)), execution_options=_UNSYNCED
            )
        )
        for record in _NOTE_RECORDS
    )
    return rows + _delete_link_threads([str(note_id)]).total()


def _delete_link_threads(note_ids: Sequence[str]) -> Counter[str]:
    """회의 중 연결 thread 의 checkpoint 를 노트별 지운 행 수로 돌려줍니다.

    안건 제목 · 적용 전 결과가 들어 있어 노트와 같이 지웁니다. 다른 행 없이 checkpoint 만 되살아난
    노트도 있습니다(지우는 사이 돌던 연결 실행이 다시 씀). 노트 수와 상관없이 표마다 한 번 지웁니다.
    """
    threads = [f"{note_id}:{name}" for note_id in note_ids for name in _LINK_THREADS]
    deleted: Counter[str] = Counter()
    if not threads:
        return deleted
    session = current_session()
    for start in range(0, len(threads), _THREADS_PER_DELETE):
        chunk = threads[start : start + _THREADS_PER_DELETE]
        for record in _CHECKPOINT_RECORDS:
            statement = (
                delete(record).where(record.thread_id.in_(chunk)).returning(record.thread_id)
            )
            deleted.update(
                thread.partition(":")[0]
                for thread in session.scalars(statement, execution_options=_UNSYNCED)
            )
    return deleted


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
