from typing import Protocol

from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgeReaderDto,
)


class ProjectKnowledge(Protocol):
    """승인된 프로젝트 항목을 읽습니다. 실패는 `KnowledgeReadError` 로 구분해 올립니다."""

    async def read_items(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemsReadDto
    ) -> KnowledgeItemsDto: ...

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto: ...


class KnowledgeChanges(Protocol):
    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        """`query.since` 승인 버전 뒤로 바뀐 항목과 끝난 항목을 한 쪽 읽습니다.

        그보다 옛 승인 버전을 주면 서버는 현재 항목 전체를 돌려줍니다. 커서는 첫 쪽의 승인 버전을 고정합니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못하거나 응답이 계약과 다를 때입니다. 이어 읽는 사이
                승인 버전이 오르면 CONFLICT 입니다.
        """
        ...
