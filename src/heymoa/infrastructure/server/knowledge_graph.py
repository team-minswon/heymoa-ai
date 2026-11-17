import httpx

from heymoa.application.dto.knowledge_graph import FrontierExpansionDto, FrontierReadDto
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto, ApprovedRelationDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.infrastructure.server.knowledge_request import (
    KnowledgeParams,
    get_knowledge,
    reader_params,
    require_version,
)
from heymoa.infrastructure.server.schemas.knowledge_graph import KnowledgeGraphBody

__all__ = ["HttpKnowledgeGraph"]

HOPS = 1
"""server 에 한 번에 시키는 홉 수입니다."""


class HttpKnowledgeGraph:
    """frontier 묶음의 직접 관계와 양 끝점을 승인 관계 조회에서 읽고, 요청과 응답이 맞는지 봅니다."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        retry: ServerReadRetryPolicy | None = None,
    ) -> None:
        self._client = client
        self._retry = retry

    async def expand_frontier(
        self, reader: KnowledgeReaderDto, query: FrontierReadDto
    ) -> FrontierExpansionDto:
        params: KnowledgeParams = reader_params(reader, query.approval_version)
        params["itemId"] = [str(reference.id) for reference in query.frontier]
        params["direction"] = query.direction.value
        params["hops"] = HOPS
        params["limit"] = query.limit
        body = await get_knowledge(
            self._client,
            query.project_id,
            "relations",
            params,
            KnowledgeGraphBody,
            self._retry,
        )
        require_version(body.approval_version, query.approval_version)
        try:
            relations = _relations_of(body, query)
            touched = {end for x in relations for end in (x.source, x.target)}
            endpoints = tuple(
                item for item in (x.to_value() for x in body.items) if item.reference in touched
            )
            return FrontierExpansionDto(body.approval_version, relations, endpoints, body.truncated)
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error


def _relations_of(
    body: KnowledgeGraphBody, query: FrontierReadDto
) -> tuple[ApprovedRelationDto, ...]:
    if any(not x.current for x in body.relations):
        raise ValueError("응답에 현재가 아닌 관계가 있습니다")
    if any(x.hop != HOPS for x in body.relations):
        raise ValueError("한 홉만 시켰는데 다른 홉의 관계가 왔습니다")
    relations = tuple(x.to_value() for x in body.relations)
    if query.approval_version is None:
        ids = frozenset(reference.id for reference in query.frontier)

        def in_frontier(end: ApprovedReferenceDto) -> bool:
            return end.id in ids
    else:
        frontier = frozenset(query.frontier)

        def in_frontier(end: ApprovedReferenceDto) -> bool:
            return end in frontier

    if any(
        not query.direction.accepts_endpoints(
            source_in_frontier=in_frontier(x.source), target_in_frontier=in_frontier(x.target)
        )
        for x in relations
    ):
        raise ValueError("응답 관계가 요청한 항목의 직접 관계가 아닙니다")
    return relations
