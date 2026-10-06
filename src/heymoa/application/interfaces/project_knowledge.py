from typing import Protocol

from heymoa.application.dto.knowledge_summary import KnowledgeSummaryDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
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


class KnowledgeChanges(Protocol):
    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        """`query.since` 승인 버전 뒤로 바뀐 항목과 끝난 항목을 한 쪽 읽습니다.

        그보다 옛 승인 버전을 주면 서버는 현재 항목 전체를 돌려줍니다. 커서는 첫 쪽의 승인 버전을 고정합니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못하거나 응답이 계약과 다를 때. 이어 읽는 사이 승인 버전이
                오르면 CONFLICT 입니다.
        """
        ...
