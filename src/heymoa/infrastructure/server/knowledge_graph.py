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
"""코어가 단계마다 부르므로 서버에는 한 홉씩만 시킵니다. 방문·예산·깊이는 코어가 셉니다."""


class HttpKnowledgeGraph:
    """frontier 묶음의 직접 관계와 양 끝점을 APP-568 관계 조회에서 읽습니다.

    판정은 하지 않고 **요청과 응답의 일치**만 봅니다 — 고정했으면 읽은 승인 버전, 관계가 요청 방향으로
    frontier 에 닿는지, 한 홉만 시켰는지. 관계가 가리키지 않는 끝점은 안쪽 값이 거절하므로
    여기서 걸러서 넘깁니다. 이어 읽기 커서는 없고(spec 「잘리면 거기서 끝난다」) 잘림만 그대로
    올립니다 — frontier 를 줄여 다시 읽는 것은 예산을 세는 코어의 몫입니다.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        retry: ServerReadRetryPolicy | None = None,
    ) -> None:
        self._client = client
        self._token = token
        self._retry = retry

    async def expand_frontier(
        self, reader: KnowledgeReaderDto, query: FrontierReadDto
    ) -> FrontierExpansionDto:
        params: KnowledgeParams = reader_params(reader, query.approval_version)
        # revision 은 안 보냅니다 — 고정한 승인 버전이나, 고정하지 않으면 서버의 현재가 revision 을 정합니다.
        params["itemId"] = [str(reference.id) for reference in query.frontier]
        params["direction"] = query.direction.value
        params["hops"] = HOPS
        params["limit"] = query.limit
        body = await get_knowledge(
            self._client,
            self._token,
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
        # 고정하지 않으면 그사이 revision 이 오른 frontier 항목이 현재 revision 으로 옵니다. id 로 맞춥니다.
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
