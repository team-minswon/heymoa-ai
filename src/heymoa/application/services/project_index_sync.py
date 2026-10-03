"""프로젝트 지식 색인을 서버의 승인 버전으로 따라잡습니다."""

from heymoa.application.dto.project_analysis.input import ApprovedItemDto
from heymoa.application.dto.project_knowledge import (
    MAX_PAGE_SIZE,
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgePageDto,
    KnowledgeReaderDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.interfaces.project_knowledge_index import ProjectKnowledgeRepository

__all__ = ["ProjectIndexSyncService"]


class ProjectIndexSyncService:
    def __init__(self, knowledge: ProjectKnowledge, index: ProjectKnowledgeRepository) -> None:
        self._knowledge = knowledge
        self._index = index

    async def catch_up(
        self, reader: KnowledgeReaderDto, project_id: Tsid, expected_version: int | None
    ) -> int:
        indexed = await self._index.find_version(project_id)
        if expected_version is not None and indexed == expected_version:
            return expected_version
        read = await self._read_items(reader, project_id, None, None)
        version = read.approval_version
        if indexed == version:
            return version
        items: list[ApprovedItemDto] = []
        while True:
            items.extend(item for item in read.page.items if item.current)
            if not read.page.more:
                break
            read = await self._read_items(reader, project_id, version, read.page.after)
        await self._index.replace_all(project_id, version, tuple(items))
        return version

    async def _read_items(
        self, reader: KnowledgeReaderDto, project_id: Tsid, version: int | None, after: Tsid | None
    ) -> KnowledgeItemsDto:
        return await self._knowledge.read_items(
            reader,
            KnowledgeItemsReadDto(project_id, version, KnowledgePageDto(after, MAX_PAGE_SIZE)),
        )
