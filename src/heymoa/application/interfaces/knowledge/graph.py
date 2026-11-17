from typing import Protocol

from heymoa.application.dto.knowledge_graph import (
    FrontierExpansionDto,
    FrontierReadDto,
    GraphTraversalDto,
    TraversalResultDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto


class KnowledgeGraph(Protocol):
    """frontier 항목 묶음의 직접 관계와 양 끝점 항목을 한 승인 버전에서 읽습니다.

    서버가 실제로 읽은 승인 버전이 요청과 다르면 `KnowledgeReadError(KnowledgeReadFailure.CONFLICT)` 를
    올립니다. scope 밖이나 옛 revision 의 frontier 도 빈 결과가 아니라 오류로 올립니다. 다음 페이지는
    같은 frontier·방향·승인 버전으로만 이어 읽습니다. 끝점 항목은 돌려준 관계의 양 끝만 싣고, 근거
    본문은 `ProjectKnowledge.read_item` 이 읽습니다.
    """

    async def expand_frontier(
        self, reader: KnowledgeReaderDto, query: FrontierReadDto
    ) -> FrontierExpansionDto: ...


class GraphTraverser(Protocol):
    """시작 항목에서 승인된 관계를 여러 단계 읽습니다.

    실패·취소·버전 충돌은 예외로 올리고 부분 결과를 만들지 않습니다.
    """

    async def traverse(
        self, reader: KnowledgeReaderDto, request: GraphTraversalDto
    ) -> TraversalResultDto: ...
