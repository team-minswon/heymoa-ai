from typing import Protocol

from heymoa.application.dto.knowledge_summary import KnowledgeSummaryDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgeReaderDto,
)
from heymoa.application.identifiers.tsid import Tsid


class ProjectKnowledge(Protocol):
    """실제 승인 사실을 읽으며 실패는 KnowledgeReadError로 구분합니다."""

    async def read_items(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemsReadDto
    ) -> KnowledgeItemsDto: ...

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto: ...

    async def read_summary(
        self,
        reader: KnowledgeReaderDto,
        project_id: Tsid,
        approval_version: int | None = None,
    ) -> KnowledgeSummaryDto: ...
