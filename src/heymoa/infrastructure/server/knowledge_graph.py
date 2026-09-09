import httpx

from heymoa.application.dto.knowledge_graph import FrontierExpansion, FrontierRead
from heymoa.application.dto.project_analysis.input import (
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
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

    판정은 하지 않고 **요청과 응답의 일치**만 봅니다 — 읽은 승인 버전, 관계가 요청 방향으로
    frontier 에 닿는지. 관계가 가리키지 않는 끝점은 안쪽 값이 거절하므로 여기서 걸러서 넘깁니다.

    서버는 이어 읽기 커서를 주지 않고 잘림만 알립니다(spec 「잘리면 거기서 끝난다」). 잘리면
    frontier 를 반으로 갈라 다시 읽어 합치고, 항목 하나짜리 frontier 가 잘리면 더 줄일 수 없어
    `INPUT_TOO_LARGE` 로 올립니다. 코어는 커서를 전제하지 않는 한 홉 확장으로 그대로 돕니다.
    """

    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def expand_frontier(
        self, reader: KnowledgeReader, query: FrontierRead
    ) -> FrontierExpansion:
        bodies = await self._read_split(reader, query, query.frontier)
        try:
            relations: dict[Tsid, ApprovedRelation] = {}
            for body in bodies:
                for relation in self._relations_of(body, query):
                    _require_same(relations.setdefault(relation.id, relation), relation)
            touched = {end for x in relations.values() for end in (x.source, x.target)}
            endpoints: dict[ApprovedReference, ApprovedItem] = {}
            for body in bodies:
                for item in (x.to_value() for x in body.items):
                    if item.reference in touched:
                        _require_same(endpoints.setdefault(item.reference, item), item)
            return FrontierExpansion(
                query.approval_version, tuple(relations.values()), tuple(endpoints.values())
            )
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error

    async def _read_split(
        self, reader: KnowledgeReader, query: FrontierRead, frontier: tuple[ApprovedReference, ...]
    ) -> list[KnowledgeGraphBody]:
        body = await self._read(reader, query, frontier)
        if not body.truncated:
            return [body]
        if len(frontier) == 1:
            raise KnowledgeReadError(KnowledgeReadFailure.INPUT_TOO_LARGE)
        half = len(frontier) // 2
        return [
            *await self._read_split(reader, query, frontier[:half]),
            *await self._read_split(reader, query, frontier[half:]),
        ]

    async def _read(
        self, reader: KnowledgeReader, query: FrontierRead, frontier: tuple[ApprovedReference, ...]
    ) -> KnowledgeGraphBody:
        params: KnowledgeParams = reader_params(reader, query.approval_version)
        # revision 은 안 보냅니다 — 승인 버전 하나가 모든 항목의 revision 을 고정합니다.
        params["itemId"] = [str(reference.id) for reference in frontier]
        params["direction"] = query.direction.value
        params["hops"] = HOPS
        params["limit"] = query.page.limit
        body = await get_knowledge(
            self._client, self._token, query.project_id, "relations", params, KnowledgeGraphBody
        )
        require_version(body.approval_version, query.approval_version)
        return body

    @staticmethod
    def _relations_of(body: KnowledgeGraphBody, query: FrontierRead) -> list[ApprovedRelation]:
        if any(not x.current for x in body.relations):
            raise ValueError("응답에 현재가 아닌 관계가 있습니다")
        if any(x.hop != HOPS for x in body.relations):
            raise ValueError("한 홉만 시켰는데 다른 홉의 관계가 왔습니다")
        relations = [x.to_value() for x in body.relations]
        frontier = frozenset(query.frontier)
        if any(
            not query.direction.accepts_endpoints(
                source_in_frontier=x.source in frontier, target_in_frontier=x.target in frontier
            )
            for x in relations
        ):
            raise ValueError("응답 관계가 요청한 항목의 직접 관계가 아닙니다")
        return relations


def _require_same[T](known: T, seen: T) -> None:
    """갈라 읽은 조각끼리 같은 키에 다른 본문이 오면 조회 계약 오류입니다."""
    if known != seen:
        raise ValueError("같은 키의 본문이 다릅니다")
