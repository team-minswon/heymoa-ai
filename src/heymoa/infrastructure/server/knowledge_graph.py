import httpx

from heymoa.application.dto.knowledge_graph import FrontierExpansion, FrontierRead
from heymoa.application.dto.project_knowledge import (
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.infrastructure.server.knowledge_request import (
    get_knowledge,
    page_params,
    read_page,
    reader_params,
    require_version,
)
from heymoa.infrastructure.server.schemas.knowledge_graph import KnowledgeGraphBody

__all__ = ["HttpKnowledgeGraph"]


class HttpKnowledgeGraph:
    """frontier 묶음의 직접 관계와 양 끝점을 서버 일괄 조회에서 읽습니다.

    판정은 하지 않고 **요청과 응답의 일치**만 봅니다 — 읽은 승인 버전, 관계가 요청 방향으로
    frontier 에 닿는지, 페이지가 요청대로인지. 관계가 가리키지 않는 끝점은 안쪽 값이 거절하므로
    여기서 걸러서 넘깁니다.
    """

    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def expand_frontier(
        self, reader: KnowledgeReader, query: FrontierRead
    ) -> FrontierExpansion:
        params = reader_params(reader, query.approval_version)
        params["itemIds"] = [str(reference.id) for reference in query.frontier]
        params["itemRevisions"] = [str(reference.revision) for reference in query.frontier]
        params["direction"] = query.direction.value
        params.update(page_params(query.page, "limit", "afterRelationId"))
        body = await get_knowledge(
            self._client, self._token, query.project_id, "relations", params, KnowledgeGraphBody
        )
        require_version(body.approval_version, query.approval_version)
        try:
            if any(not x.current for x in body.relations.items):
                raise ValueError("응답에 현재가 아닌 관계가 있습니다")
            relations = tuple(x.to_value() for x in body.relations.items)
            frontier = frozenset(query.frontier)
            if any(
                not query.direction.accepts_endpoints(
                    source_in_frontier=x.source in frontier, target_in_frontier=x.target in frontier
                )
                for x in relations
            ):
                raise ValueError("응답 관계가 요청한 항목의 직접 관계가 아닙니다")
            page = read_page(body.relations, relations, tuple(x.id for x in relations), query.page)
            touched = {end for x in relations for end in (x.source, x.target)}
            endpoints = tuple(
                item for item in (x.to_value() for x in body.endpoints) if item.reference in touched
            )
            return FrontierExpansion(body.approval_version, relations, endpoints, page.after)
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error
