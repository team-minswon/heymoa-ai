"""프로젝트 지식 색인을 서버의 승인 버전으로 따라잡습니다."""

from heymoa.application.dto.project_knowledge import KnowledgeChangesReadDto, KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge_index import (
    KnowledgeChanges,
    ProjectKnowledgeRepository,
)

__all__ = ["ProjectIndexSyncService"]


class ProjectIndexSyncService:
    def __init__(self, changes: KnowledgeChanges, index: ProjectKnowledgeRepository) -> None:
        self._changes = changes
        self._index = index

    async def catch_up(
        self, reader: KnowledgeReaderDto, project_id: Tsid, expected_version: int | None
    ) -> None:
        """두 분석이 같은 색인을 동시에 따라잡아도 잠그지 않습니다. 덮어쓰기와 판 올리기가 순서와 무관합니다.

        이어 읽는 사이 서버 판이 올라도 첫 응답의 판만 적습니다. 그 뒤 것은 다음 따라잡기가 다시 읽습니다.
        """
        indexed = await self._index.find_version(project_id)
        if indexed is not None and expected_version is not None and indexed >= expected_version:
            return
        since = indexed or 0
        changes = await self._changes.read_changes(
            reader, KnowledgeChangesReadDto(project_id, since)
        )
        version = changes.approval_version
        await self._index.apply_changes(project_id, changes.items, changes.ended)
        while changes.cursor is not None:
            query = KnowledgeChangesReadDto(project_id, since, changes.cursor)
            changes = await self._changes.read_changes(reader, query)
            await self._index.apply_changes(project_id, changes.items, changes.ended)
        await self._index.advance_version(project_id, version)
