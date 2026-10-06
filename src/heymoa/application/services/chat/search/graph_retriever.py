import time
from collections.abc import Callable, Sequence

from heymoa.application.dto.knowledge_graph import (
    FrontierExpansionDto,
    FrontierReadDto,
    GraphTraversalDto,
    TraversalResultDto,
)
from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge_graph import KnowledgeGraph
from heymoa.application.interfaces.project_knowledge_index import KnowledgeScoreDto
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome

__all__ = ["GraphRetriever", "rank_neighbors"]


def rank_neighbors(
    neighbors: Sequence[ApprovedReferenceDto], axes: Sequence[KnowledgeScoreDto]
) -> list[ApprovedReferenceDto]:
    """이웃을 찾는 것과 뜻이 가까운 순서로 정렬합니다.

    가까움은 의미 축 하나입니다. 의미 축이 없는 이웃(색인에 없거나, revision 이 달라 다른 판이거나,
    임베딩 전)은 버리지 않고 뒤에 받은 순서로 둡니다. 같은 값이면 받은 순서입니다.
    """
    semantic = {each.reference: each.semantic for each in axes if each.semantic is not None}
    measured = sorted(
        (each for each in neighbors if each in semantic), key=lambda each: -semantic[each]
    )
    return [*measured, *(each for each in neighbors if each not in semantic)]


class GraphRetriever:
    """시작 항목에서 frontier 를 순차 확장합니다. 요청이 승인 버전을 고정했으면 그 버전 안에서만 읽습니다.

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

    async def traverse(
        self, reader: KnowledgeReaderDto, request: GraphTraversalDto
    ) -> TraversalResultDto:
        """요청 깊이가 정책 상한을 넘으면 거절하지 않고 상한까지 읽습니다.

        부르는 쪽은 자기가 요청한 깊이를 알고 결과의 `DEPTH_LIMIT` 과 `depth` 를 보므로,
        잘렸다는 사실을 사용자에게 적을 수 있습니다. 거절하면 그 왕복만큼 답이 늦습니다.
        """
        progress = _TraversalProgress(request, self._policy, self._monotonic)
        while progress.has_pending_read:
            limit = progress.exceeded_limit()
            if limit is not None:
                return progress.build_result(limit)
            try:
                expansion = await self._graph.expand_frontier(reader, progress.build_query())
            except KnowledgeReadError as error:
                progress.narrow_rejected(error)
                continue
            progress.merge_expansion(expansion)
        return progress.build_result(progress.settled_outcome())


class _TraversalProgress:
    """탐색 하나의 진행 상태입니다. 무엇을 다음에 읽고 언제 멈추는지가 전부 여기 있습니다.

    한 단계의 frontier 는 조각(chunk) 줄로 읽습니다. 서버가 상한에 잘라 알리면 그 조각을 반으로
    갈라 줄 앞에 되돌려 놓습니다 — 이어 읽기 커서가 없어서 좁혀서 다시 읽는 것이 계약입니다.
    조각 하나가 항목 하나인데도 잘리면 더 줄일 수 없어 받은 만큼만 싣고 관계 상한으로 멈춥니다.
    단계는 처음부터 `max_frontier` 이하의 조각으로 나눠 둡니다. 서버가 요청 예산을 넘었다고
    거절해도(`INVALID_REQUEST`) 같은 방식으로 갈라 다시 읽습니다 — 서버 상한이 정책보다 줄었을 때의
    안전망입니다.
    읽기 하나가 조회 하나이므로 조회·시간 예산은 조각마다 봅니다.

    이 서비스 밖에서 부르지 않는 상태라 같은 파일에 둡니다.
    """

    def __init__(
        self,
        request: GraphTraversalDto,
        policy: KnowledgeGraphPolicy,
        monotonic: Callable[[], float],
    ) -> None:
        self._request = request
        self._policy = policy
        self._monotonic = monotonic
        self._started = monotonic()
        self._levels_left = min(request.depth, policy.max_depth)
        self._level: tuple[ApprovedReferenceDto, ...] = request.start
        self._widest = 0
        self._chunk_count = 0
        self._chunks: list[tuple[ApprovedReferenceDto, ...]] = []
        if self._levels_left > 0:
            self._plan_chunks()
        self._level_started = False
        self._clipped = False
        self._rejection: KnowledgeReadError | None = None
        self._unconfirmed: set[ApprovedReferenceDto] = set()
        self._reads = 0
        self._visited: set[ApprovedReferenceDto] = set()
        self._items: dict[ApprovedReferenceDto, ApprovedItemDto] = {}
        self._relations: dict[Tsid, ApprovedRelationDto] = {}
        self._discovered: list[ApprovedReferenceDto] = []

    @property
    def has_pending_read(self) -> bool:
        """이 단계에 아직 안 읽은 조각이 있습니다. 단계가 끝나면 다음 단계의 조각으로 채웁니다."""
        return bool(self._chunks)

    def build_query(self) -> FrontierReadDto:
        return FrontierReadDto(
            self._request.project_id,
            self._request.approval_version,
            self._chunks[0],
            self._request.direction,
            self._policy.page_limit,
        )

    def merge_expansion(self, expansion: FrontierExpansionDto) -> None:
        pinned = self._request.approval_version
        if pinned is not None and expansion.approval_version != pinned:
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
        self._reads += 1
        self._level_started = True
        chunk = self._chunks.pop(0)
        self._unconfirmed.difference_update(chunk)
        if not self._unconfirmed:
            self._rejection = None
        for item in expansion.endpoints:
            _require_same(self._items.setdefault(item.reference, item), item)
            if item.reference not in self._visited and item.reference not in self._level:
                self._discovered.append(item.reference)
        for relation in expansion.relations:
            _require_same(self._relations.setdefault(relation.id, relation), relation)
        if expansion.truncated:
            self._requeue_narrower(chunk)
        elif not self._chunks:
            self._advance_level()

    def narrow_rejected(self, error: KnowledgeReadError) -> None:
        """서버가 요청 예산 초과로 거절한 조각을 반으로 갈라 다시 읽습니다.

        서버는 예산 초과를 다른 형식 오류와 같은 `BAD_REQUEST` 로 답해서 둘을 가를 수 없습니다.
        항목 하나짜리 조각까지 거절되면 예산 탓이 아니므로 그대로 올립니다. 거절 뒤 읽기가 하나도
        받아들여지기 전에 다른 상한에 닿아도 이 거절을 올립니다 — 형식 오류일 수 있는 거절을
        부분 결과로 덮지 않습니다. 거절된 조각의 항목이 전부 다시 읽힐 때까지 거절을 들고 있습니다.
        반쪽 하나만 받아들여져도 나머지 반쪽에 형식 오류가 남아 있을 수 있습니다.
        """
        chunk = self._chunks[0]
        if error.code is not KnowledgeReadFailure.INVALID_REQUEST or len(chunk) == 1:
            raise error
        self._rejection = error
        self._unconfirmed.update(chunk)
        self._reads += 1
        self._chunks.pop(0)
        self._requeue_narrower(chunk)

    def _requeue_narrower(self, chunk: tuple[ApprovedReferenceDto, ...]) -> None:
        """잘린 조각을 반으로 갈라 줄 앞에 되돌립니다. 받은 앞부분은 이미 실었고 다시 읽으면 겹칩니다.

        항목 하나인데도 잘리면 더 줄일 수 없습니다. 그 항목을 줄에 그대로 두어 unread 에
        서게 하고, 관계 상한으로 멈추게 표시합니다.
        """
        if len(chunk) == 1:
            self._clipped = True
            self._chunks.insert(0, chunk)
            return
        half = len(chunk) // 2
        self._chunks[:0] = [chunk[:half], chunk[half:]]

    def _advance_level(self) -> None:
        self._visited.update(self._level)
        self._level = tuple(dict.fromkeys(self._discovered))
        self._discovered = []
        self._levels_left -= 1
        self._level_started = False
        self._chunks = []
        if self._level and self._levels_left > 0:
            self._plan_chunks()

    def _plan_chunks(self) -> None:
        """이 단계 frontier 를 서버가 한 번에 받는 크기 이하의 조각으로 나눕니다."""
        size = self._policy.max_frontier
        self._chunks = [self._level[i : i + size] for i in range(0, len(self._level), size)]
        self._widest = max(self._widest, len(self._level))
        self._chunk_count += len(self._chunks)

    def exceeded_limit(self) -> TraversalOutcome | None:
        policy = self._policy
        if self._reads >= policy.max_reads:
            return TraversalOutcome.READ_LIMIT
        if self._monotonic() - self._started >= policy.timeout_seconds:
            return TraversalOutcome.TIME_LIMIT
        if len(self._items) >= policy.max_items:
            return TraversalOutcome.ITEM_LIMIT
        if len(self._relations) >= policy.max_relations or self._clipped:
            return TraversalOutcome.RELATION_LIMIT
        return None

    def settled_outcome(self) -> TraversalOutcome:
        """더 읽을 것이 없을 때의 사유입니다. 다음 단계 항목이 남았으면 깊이가 다한 것입니다."""
        if self._level:
            return TraversalOutcome.DEPTH_LIMIT
        return TraversalOutcome.COMPLETE if self._relations else TraversalOutcome.NO_RELATIONS

    def build_result(self, outcome: TraversalOutcome) -> TraversalResultDto:
        if self._rejection is not None:
            raise self._rejection
        unread = self._unread() if outcome.is_partial else ()
        return TraversalResultDto(
            self._request.approval_version,
            outcome,
            tuple(self._items.values()),
            tuple(self._relations.values()),
            unread,
            self._reads,
            self._reached_depth(),
            self._widest,
            self._chunk_count,
        )

    def _unread(self) -> tuple[ApprovedReferenceDto, ...]:
        """단계 중간이면 남은 조각과 그때까지 발견한 다음 단계, 단계 사이면 다음 단계 전부입니다."""
        if not self._chunks:
            return self._level
        pending = (reference for chunk in self._chunks for reference in chunk)
        return tuple(dict.fromkeys((*pending, *self._discovered)))

    def _reached_depth(self) -> int:
        """읽기 시작한 단계 수입니다. 조각 중간에 멈춘 단계도 읽은 것으로 셉니다."""
        allowed = min(self._request.depth, self._policy.max_depth)
        finished = allowed - self._levels_left
        return finished + (1 if self._level_started else 0)


def _require_same[T](known: T, seen: T) -> None:
    """같은 승인 버전·같은 키로 다른 본문이 오면 조회 계약 오류입니다."""
    if known != seen:
        raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE)
