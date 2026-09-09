import time
from collections.abc import Callable

from heymoa.application.dto.knowledge_graph import (
    FrontierExpansion,
    FrontierRead,
    GraphTraversal,
    TraversalResult,
)
from heymoa.application.dto.project_analysis.input import (
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge_graph import KnowledgeGraph
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome

__all__ = ["GraphRetriever"]


class GraphRetriever:
    """시작 항목에서 frontier 를 한 승인 버전 안에서 순차 확장합니다.

    항목 ID/revision 이 방문 키, 관계 ID 가 중복 제거 키입니다. 재방문 확장은 막되 순환·합류
    관계는 지우지 않습니다. 실패·취소·버전 충돌은 예외로 올리고 부분 결과를 만들지 않습니다.
    """

    def __init__(
        self,
        graph: KnowledgeGraph,
        policy: KnowledgeGraphPolicy,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._graph = graph
        self._policy = policy
        self._monotonic = monotonic

    async def traverse(self, reader: KnowledgeReader, request: GraphTraversal) -> TraversalResult:
        """요청 깊이가 정책 상한을 넘으면 거절하지 않고 상한까지 읽습니다.

        부르는 쪽은 자기가 요청한 깊이를 알고 결과의 `DEPTH_LIMIT` 과 `depth` 를 보므로,
        잘렸다는 사실을 사용자에게 적을 수 있습니다. 거절하면 그 왕복만큼 답이 늦습니다.
        """
        progress = _TraversalProgress(request, self._policy, self._monotonic)
        while progress.has_pending_read:
            limit = progress.exceeded_limit()
            if limit is not None:
                return progress.build_result(limit)
            expansion = await self._graph.expand_frontier(reader, progress.build_query())
            progress.merge_expansion(expansion)
        return progress.build_result(progress.settled_outcome())


class _TraversalProgress:
    """탐색 하나의 진행 상태입니다. 무엇을 다음에 읽고 언제 멈추는지가 전부 여기 있습니다.

    이 서비스 밖에서 부르지 않는 상태라 같은 파일에 둡니다.
    """

    def __init__(
        self, request: GraphTraversal, policy: KnowledgeGraphPolicy, monotonic: Callable[[], float]
    ) -> None:
        self._request = request
        self._policy = policy
        self._monotonic = monotonic
        self._started = monotonic()
        self._frontier = request.start
        self._after: Tsid | None = None
        self._levels_left = min(request.depth, policy.max_depth)
        self._reads = 0
        self._visited: set[ApprovedReference] = set()
        self._items: dict[ApprovedReference, ApprovedItem] = {}
        self._relations: dict[Tsid, ApprovedRelation] = {}
        self._discovered: list[ApprovedReference] = []

    @property
    def has_pending_read(self) -> bool:
        """현재 frontier 의 다음 페이지가 있거나, 새 단계를 시작할 깊이가 남았습니다."""
        return bool(self._frontier) and (self._after is not None or self._levels_left > 0)

    def build_query(self) -> FrontierRead:
        return FrontierRead(
            self._request.project_id,
            self._request.approval_version,
            self._frontier,
            self._request.direction,
            KnowledgePage(self._after, self._policy.page_limit),
        )

    def merge_expansion(self, expansion: FrontierExpansion) -> None:
        if expansion.approval_version != self._request.approval_version:
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
        self._reads += 1
        for item in expansion.endpoints:
            _require_same(self._items.setdefault(item.reference, item), item)
            if item.reference not in self._visited and item.reference not in self._frontier:
                self._discovered.append(item.reference)
        for relation in expansion.relations:
            _require_same(self._relations.setdefault(relation.id, relation), relation)
        self._after = expansion.after
        if self._after is None:
            self._advance_level()

    def _advance_level(self) -> None:
        self._visited.update(self._frontier)
        self._frontier = tuple(dict.fromkeys(self._discovered))
        self._discovered = []
        self._levels_left -= 1

    def exceeded_limit(self) -> TraversalOutcome | None:
        policy = self._policy
        if self._reads >= policy.max_reads:
            return TraversalOutcome.READ_LIMIT
        if self._monotonic() - self._started >= policy.timeout_seconds:
            return TraversalOutcome.TIME_LIMIT
        if len(self._items) >= policy.max_items:
            return TraversalOutcome.ITEM_LIMIT
        if len(self._relations) >= policy.max_relations:
            return TraversalOutcome.RELATION_LIMIT
        return None

    def settled_outcome(self) -> TraversalOutcome:
        """더 읽을 것이 없을 때의 사유입니다. frontier 가 남았으면 깊이가 다한 것입니다."""
        if self._frontier:
            return TraversalOutcome.DEPTH_LIMIT
        return TraversalOutcome.COMPLETE if self._relations else TraversalOutcome.NO_RELATIONS

    def build_result(self, outcome: TraversalOutcome) -> TraversalResult:
        unread = (*self._frontier, *dict.fromkeys(self._discovered)) if outcome.is_partial else ()
        return TraversalResult(
            self._request.approval_version,
            outcome,
            tuple(self._items.values()),
            tuple(self._relations.values()),
            unread,
            self._reads,
            self._reached_depth(),
        )

    def _reached_depth(self) -> int:
        """읽기 시작한 단계 수입니다. 페이지 중간에 멈춘 단계도 읽은 것으로 셉니다."""
        allowed = min(self._request.depth, self._policy.max_depth)
        finished = allowed - self._levels_left
        return finished + (1 if self._after is not None else 0)


def _require_same[T](known: T, seen: T) -> None:
    """같은 승인 버전·같은 키로 다른 본문이 오면 조회 계약 오류입니다."""
    if known != seen:
        raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE)
