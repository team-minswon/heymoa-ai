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

    응답의 승인 버전은 서버가 실제로 읽은 것이고, 요청한 버전과 다르면 `KnowledgeReadError(KnowledgeReadFailure.CONFLICT)`
    로 올립니다. scope 밖·옛 revision 의 frontier 는 빈 결과로 숨기지 않고 오류로 올립니다.
    다음 페이지는 같은 frontier·방향·승인 버전으로만 이어 읽고, 다른 frontier 에 cursor 를 재사용하지
    않습니다. 끝점 항목은 돌려준 관계의 양 끝 전부이고 그 밖의 항목은 싣지 않습니다 — 서버가
    여분을 주면 어댑터가 걸러서 넘깁니다. 근거 본문은 여기서 주지 않고
    `ProjectKnowledge.read_item` 이 따로 읽습니다.
    """

    async def expand_frontier(
        self, reader: KnowledgeReaderDto, query: FrontierReadDto
    ) -> FrontierExpansionDto: ...


class GraphTraverser(Protocol):
    """시작 항목에서 승인된 관계를 여러 단계 읽습니다. 도구가 보는 면입니다.

    구현은 `GraphRetriever` 이고, 관측 어댑터가 같은 면으로 감쌉니다. 실패·취소·버전 충돌은
    예외로 올리고 부분 결과를 만들지 않습니다.
    """

    async def traverse(
        self, reader: KnowledgeReaderDto, request: GraphTraversalDto
    ) -> TraversalResultDto: ...
