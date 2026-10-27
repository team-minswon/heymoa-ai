"""프로젝트·채팅 단위 삭제입니다. 표식이 쓰기와 같은 행 잠금으로 늦은 쓰기를 막아 sweep 이 필요 없습니다."""

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.deleted_scopes import DeletedScopeRepository
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.checkpoints.records import (
    CheckpointBlobRecord,
    CheckpointRecord,
    CheckpointWriteRecord,
)
from heymoa.infrastructure.persistence.checkpoints.turn_fence import close_chat_fence
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import current_session
from heymoa.infrastructure.persistence.search.records.meeting_record_item import (
    MeetingRecordItemRecord,
    MeetingRecordVersionRecord,
)
from heymoa.infrastructure.persistence.search.records.project_knowledge_item import (
    ProjectKnowledgeItemRecord,
    ProjectKnowledgeVersionRecord,
)

__all__ = ["DELETED_PROJECT_VERSION", "DeletedScopeDao"]

DELETED_PROJECT_VERSION = 2**63 - 1
"""삭제된 프로젝트의 쓰기 판입니다. 어느 승인 판도 이보다 크지 않아 색인 쓰기·판 전진이 모두 거절됩니다."""

_CHECKPOINT_RECORDS = (CheckpointWriteRecord, CheckpointBlobRecord, CheckpointRecord)
_UNSYNCED = {"synchronize_session": False}


@component
class DeletedScopeDao(BaseDao, DeletedScopeRepository):
    @transactional()
    def delete_project(self, project_id: Tsid) -> int:
        """지식 색인과 회의록 항목 색인(APP-1462)을 지우고, 두 판 표에 삭제 표식을 남깁니다."""
        session = current_session()
        deleted = 0
        for version, item in (
            (ProjectKnowledgeVersionRecord, ProjectKnowledgeItemRecord),
            (MeetingRecordVersionRecord, MeetingRecordItemRecord),
        ):
            statement = insert(version).values(
                project_id=str(project_id),
                approval_version=None,
                replacing_version=DELETED_PROJECT_VERSION,
            )
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[version.project_id],
                    set_={"approval_version": None, "replacing_version": DELETED_PROJECT_VERSION},
                )
            )
            deleted += _rowcount(
                session.execute(
                    delete(item).where(item.project_id == str(project_id)),
                    execution_options=_UNSYNCED,
                )
            )
        return deleted

    @transactional()
    def delete_chat(self, chat_id: Tsid) -> int:
        close_chat_fence(str(chat_id))
        session = current_session()
        return sum(
            _rowcount(
                session.execute(
                    delete(record).where(record.thread_id == str(chat_id)),
                    execution_options=_UNSYNCED,
                )
            )
            for record in _CHECKPOINT_RECORDS
        )


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
