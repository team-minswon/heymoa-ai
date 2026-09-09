from typing import Protocol

from heymoa.application.dto.knowledge_summary import KnowledgeSummary
from heymoa.application.dto.project_knowledge import (
    KnowledgeItem,
    KnowledgeItemRead,
    KnowledgeItems,
    KnowledgeItemsRead,
    KnowledgeReader,
)
from heymoa.application.identifiers.tsid import Tsid


class ProjectKnowledge(Protocol):
    """실제 승인 사실을 읽으며 실패는 KnowledgeReadError로 구분합니다."""

    async def read_items(
        self, reader: KnowledgeReader, query: KnowledgeItemsRead
    ) -> KnowledgeItems: ...

    async def read_item(
        self, reader: KnowledgeReader, query: KnowledgeItemRead
    ) -> KnowledgeItem: ...

    async def read_summary(
        self,
        reader: KnowledgeReader,
        project_id: Tsid,
        approval_version: int | None = None,
    ) -> KnowledgeSummary: ...
