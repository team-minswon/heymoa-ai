import asyncio
from dataclasses import replace

import pytest

from heymoa.application.dto.knowledge_graph import (
    FrontierExpansionDto,
    FrontierReadDto,
    GraphTraversalDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto, KnowledgeReadError
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection, TraversalOutcome
from tests.unit.application.knowledge_graph.graph_double import (
    PROJECT,
    READER,
    VERSION,
    FakeKnowledgeGraph,
    item,
    policy,
    relation,
)

TASK, DECISION, ISSUE, SIDE = item(1), item(2), item(3), item(4)
CHAIN = FakeKnowledgeGraph(
    (TASK, DECISION, ISSUE),
    (relation(11, TASK, DECISION), relation(12, DECISION, ISSUE)),
)
FAN = FakeKnowledgeGraph(
    (TASK, DECISION, ISSUE, SIDE),
    (*CHAIN.relations, relation(15, TASK, SIDE)),
)


def traversal(
    start: tuple[ApprovedItemDto, ...] = (TASK,),
    depth: int = 3,
    direction: TraversalDirection = TraversalDirection.OUTGOING,
) -> GraphTraversalDto:
    return GraphTraversalDto(
        PROJECT, VERSION, tuple(entry.reference for entry in start), direction, depth
    )


def fresh(
    graph: FakeKnowledgeGraph, **policy_overrides: int | float
) -> tuple[FakeKnowledgeGraph, GraphRetriever]:
    copy = replace(graph, queries=[])
    return copy, GraphRetriever(copy, policy(**policy_overrides))


async def test_작업에서_결정을_거쳐_배경_이슈까지_읽습니다() -> None:
    _, retriever = fresh(CHAIN)
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, {i.reference.id for i in result.items}, len(result.relations)) == (
        TraversalOutcome.COMPLETE,
        {Tsid(1), Tsid(2), Tsid(3)},
        2,
    )


async def test_순환_관계는_남기고_다시_확장하지는_않습니다() -> None:
    graph, retriever = fresh(
        FakeKnowledgeGraph(
            (TASK, DECISION), (relation(11, TASK, DECISION), relation(13, DECISION, TASK))
        )
    )
    result = await retriever.traverse(READER, traversal(depth=5))
    assert (len(result.relations), len(graph.queries), result.outcome) == (
        2,
        2,
        TraversalOutcome.COMPLETE,
    )


async def test_합류하는_항목은_한_번만_들고_관계는_둘_다_남깁니다() -> None:
    _, retriever = fresh(
        FakeKnowledgeGraph(
            (TASK, SIDE, DECISION), (relation(11, TASK, DECISION), relation(14, SIDE, DECISION))
        )
    )
    result = await retriever.traverse(READER, traversal(start=(TASK, SIDE)))
    assert (len(result.items), len(result.relations)) == (3, 2)


async def test_같은_ID_의_다른_revision_은_별개_항목으로_확장합니다() -> None:
    """방문 키가 ID/revision 이라 이력 끝점은 따로 읽습니다. 현재 사실 여부는 `current` 가 말합니다."""
    old_task = item(1, revision=2)
    graph, retriever = fresh(
        FakeKnowledgeGraph(
            (TASK, DECISION, old_task),
            (relation(11, TASK, DECISION), relation(16, DECISION, old_task)),
        )
    )
    result = await retriever.traverse(READER, traversal())
    assert (len(result.items), graph.queries[2].frontier) == (3, (old_task.reference,))


async def test_잘린_조각은_반으로_갈라_다시_읽고_읽기마다_조회로_셉니다() -> None:
    """이어 읽기 커서가 없습니다. 잘림은 요청이 과했다는 신호라 좁혀서 다시 부르고, 그 재조회도
    조회 예산에 듭니다 — 어댑터가 몰래 나누면 예산이 조회 수만큼 곱해집니다."""
    graph, retriever = fresh(CHAIN, page_limit=1)
    result = await retriever.traverse(READER, traversal(start=(TASK, DECISION), depth=1))
    assert (
        [q.frontier for q in graph.queries],
        len(result.relations),
        result.reads,
        result.outcome,
    ) == (
        [(TASK.reference, DECISION.reference), (TASK.reference,), (DECISION.reference,)],
        2,
        3,
        TraversalOutcome.DEPTH_LIMIT,
    )


async def test_항목_하나가_상한을_넘으면_받은_만큼_싣고_관계_상한으로_멈춥니다() -> None:
    """더 줄일 조각이 없습니다. 부분 결과로 끝내고 그 항목을 읽지 못한 것으로 남깁니다."""
    _, retriever = fresh(FAN, page_limit=1)
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, len(result.relations), TASK.reference in result.unread) == (
        TraversalOutcome.RELATION_LIMIT,
        1,
        True,
    )


async def test_조각_사이에_승인_버전이_바뀌면_충돌로_끝냅니다() -> None:
    graph, retriever = fresh(CHAIN, page_limit=1)
    graph.version_after_reads = 1
    with pytest.raises(KnowledgeReadError, match="CONFLICT"):
        await retriever.traverse(READER, traversal(start=(TASK, DECISION)))


async def test_버전을_고정하지_않은_탐색은_조각_사이에_버전이_바뀌어도_끝까지_읽습니다() -> None:
    graph, retriever = fresh(CHAIN, page_limit=1)
    graph.version_after_reads = 1
    start = (TASK.reference, DECISION.reference)
    unpinned = GraphTraversalDto(PROJECT, None, start, TraversalDirection.OUTGOING, 3)
    result = await retriever.traverse(READER, unpinned)
    assert (result.outcome, result.approval_version) == (TraversalOutcome.COMPLETE, None)


async def test_조회_실패는_부분_결과로_바꾸지_않고_그대로_올립니다() -> None:
    _, retriever = fresh(CHAIN)
    stale = replace(TASK, reference=replace(TASK.reference, revision=7))
    with pytest.raises(KnowledgeReadError, match="NOT_FOUND"):
        await retriever.traverse(READER, traversal(start=(stale,)))


async def test_같은_ID_revision_에_다른_본문이_오면_조회_계약_오류입니다() -> None:
    """한 응답 안의 중복은 값이 거절하고, 여기서는 frontier 사이에 본문이 달라지는 경우입니다."""

    class Drifting(FakeKnowledgeGraph):
        async def expand_frontier(
            self, reader: KnowledgeReaderDto, query: FrontierReadDto
        ) -> FrontierExpansionDto:
            expansion = await super().expand_frontier(reader, query)
            self.items = (TASK, replace(DECISION, content="다른 본문"), ISSUE)
            return expansion

    retriever = GraphRetriever(Drifting(CHAIN.items, CHAIN.relations), policy())
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await retriever.traverse(READER, traversal())


async def test_깊이에_닿으면_남은_frontier_를_돌려줍니다() -> None:
    _, retriever = fresh(CHAIN)
    result = await retriever.traverse(READER, traversal(depth=1))
    assert (result.outcome, result.unread, result.depth) == (
        TraversalOutcome.DEPTH_LIMIT,
        (DECISION.reference,),
        1,
    )


async def test_요청_깊이가_정책_상한을_넘으면_상한까지_읽고_깊이_제한으로_돌려줍니다() -> None:
    """거절하면 모델이 다시 부르는 왕복만큼 답이 늦습니다. 잘린 사실은 사유와 깊이로 남습니다."""
    _, retriever = fresh(CHAIN, max_depth=1)
    result = await retriever.traverse(READER, traversal(depth=3))
    assert (result.outcome, result.depth, result.unread) == (
        TraversalOutcome.DEPTH_LIMIT,
        1,
        (DECISION.reference,),
    )


async def test_조회_횟수_상한에_닿으면_다음_frontier_가_남습니다() -> None:
    _, retriever = fresh(CHAIN, max_reads=1)
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, result.unread, result.reads) == (
        TraversalOutcome.READ_LIMIT,
        (DECISION.reference,),
        1,
    )


async def test_조각_중간에_상한에_닿으면_읽던_frontier_도_남습니다() -> None:
    """읽기 시작한 단계는 도달 깊이에 셉니다. 안 세면 관측이 한 단계 작게 봅니다."""
    _, retriever = fresh(CHAIN, page_limit=1, max_reads=1)
    result = await retriever.traverse(READER, traversal(start=(TASK, DECISION)))
    assert (result.outcome, result.unread, result.depth) == (
        TraversalOutcome.READ_LIMIT,
        (TASK.reference, DECISION.reference),
        1,
    )


async def test_상한이_딱_맞으면_잘린_것이_아니라_완료입니다() -> None:
    """상한은 읽기 직전에 봅니다. 마지막 읽기가 상한과 같아도 더 읽을 것이 없으면 완료입니다."""
    _, retriever = fresh(CHAIN, max_reads=3)
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, result.reads) == (TraversalOutcome.COMPLETE, 3)


async def test_항목_상한에_닿으면_그_사유로_멈춥니다() -> None:
    _, retriever = fresh(CHAIN, max_items=2)
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, len(result.items)) == (TraversalOutcome.ITEM_LIMIT, 2)


async def test_관계_상한에_닿으면_그_사유로_멈춥니다() -> None:
    _, retriever = fresh(CHAIN, max_relations=1)
    result = await retriever.traverse(READER, traversal())
    assert result.outcome is TraversalOutcome.RELATION_LIMIT


async def test_시간_예산이_다하면_그_사유로_멈춥니다() -> None:
    clock = iter([0.0, 0.0, 11.0, 11.0])
    retriever = GraphRetriever(replace(CHAIN, queries=[]), policy(), monotonic=lambda: next(clock))
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, result.unread) == (TraversalOutcome.TIME_LIMIT, (DECISION.reference,))


async def test_관계가_하나도_없으면_빈_관계로_끝납니다() -> None:
    _, retriever = fresh(FakeKnowledgeGraph((TASK,), ()))
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, result.items, result.reads) == (TraversalOutcome.NO_RELATIONS, (), 1)


async def test_들어오는_방향으로_읽어도_관계는_원래_방향입니다() -> None:
    _, retriever = fresh(CHAIN)
    result = await retriever.traverse(
        READER, traversal(start=(ISSUE,), direction=TraversalDirection.INCOMING)
    )
    assert [(r.source.id, r.target.id) for r in result.relations] == [
        (Tsid(2), Tsid(3)),
        (Tsid(1), Tsid(2)),
    ]


async def test_취소는_부분_결과로_바꾸지_않고_그대로_올립니다() -> None:
    class Cancelling(FakeKnowledgeGraph):
        async def expand_frontier(
            self, reader: KnowledgeReaderDto, query: FrontierReadDto
        ) -> FrontierExpansionDto:
            raise asyncio.CancelledError

    retriever = GraphRetriever(Cancelling((TASK,), ()), policy())
    with pytest.raises(asyncio.CancelledError):
        await retriever.traverse(READER, traversal())


async def test_승인_버전이_바뀐_응답은_본문까지_달라져도_충돌로_올립니다() -> None:
    """**승인 버전은 병합 전에 봅니다.** 뒤에서 보면 다른 승인 버전의 항목이 이미 섞인 뒤라,
    올라가는 오류도 계약 오류로 바뀝니다."""

    class Drifting(FakeKnowledgeGraph):
        async def expand_frontier(
            self, reader: KnowledgeReaderDto, query: FrontierReadDto
        ) -> FrontierExpansionDto:
            expansion = await super().expand_frontier(reader, query)
            self.items = (TASK, replace(DECISION, content="다른 본문"), ISSUE)
            return expansion

    graph = Drifting(CHAIN.items, CHAIN.relations, version_after_reads=1)
    with pytest.raises(KnowledgeReadError, match="CONFLICT"):
        await GraphRetriever(graph, policy()).traverse(READER, traversal())


async def test_같은_관계_ID_에_다른_본문이_오면_조회_계약_오류입니다() -> None:
    """방향을 양쪽으로 열면 같은 관계가 두 frontier 에서 옵니다. 그때 본문이 갈리면 어느 쪽을
    답에 실을지 고를 수 없습니다."""

    class Drifting(FakeKnowledgeGraph):
        async def expand_frontier(
            self, reader: KnowledgeReaderDto, query: FrontierReadDto
        ) -> FrontierExpansionDto:
            expansion = await super().expand_frontier(reader, query)
            self.relations = tuple(replace(rel, reason="다른 이유") for rel in self.relations)
            return expansion

    graph = Drifting(CHAIN.items, CHAIN.relations)
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await GraphRetriever(graph, policy()).traverse(
            READER, traversal(direction=TraversalDirection.BOTH)
        )


async def test_서로를_가리키는_시작_항목은_읽지_못한_frontier_에_한_번만_남습니다() -> None:
    """이미 frontier 에 있는 항목이 끝점으로 되돌아와도 다음 frontier 로 다시 세지 않습니다."""
    _, retriever = fresh(
        FakeKnowledgeGraph(
            (TASK, DECISION), (relation(11, TASK, DECISION), relation(13, DECISION, TASK))
        ),
        page_limit=1,
        max_reads=1,
    )
    result = await retriever.traverse(READER, traversal(start=(TASK, DECISION)))
    assert result.unread == (TASK.reference, DECISION.reference)


async def test_시작_항목_중_하나만_관계가_있어도_완료로_끝납니다() -> None:
    """관계가 하나도 없을 때만 빈 관계 종료입니다. 고립된 시작 항목 하나가 그 사유를 뺏으면
    도구가 "연결이 없다"고 잘못 답합니다."""
    _, retriever = fresh(
        FakeKnowledgeGraph((TASK, DECISION, SIDE), (relation(11, TASK, DECISION),))
    )
    result = await retriever.traverse(READER, traversal(start=(TASK, SIDE)))
    assert result.outcome is TraversalOutcome.COMPLETE


async def test_첫_읽기_전에_시간이_다하면_한_번도_읽지_않습니다() -> None:
    """시간 상한은 읽기 직전에 봅니다. 시작 직후 이미 넘었으면 조회를 하나도 보내지 않습니다."""
    graph = replace(CHAIN, queries=[])
    clock = iter([0.0, 11.0])
    retriever = GraphRetriever(graph, policy(), monotonic=lambda: next(clock))
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, graph.queries, result.depth) == (TraversalOutcome.TIME_LIMIT, [], 0)


async def test_관계_상한을_넘더라도_한_번_읽기_넘게는_넘지_않습니다() -> None:
    """상한은 읽기 직전에 보므로 마지막 한 번 읽기만큼 넘습니다. 그 이상 넘으면 예산이
    읽기 수만큼 곱해집니다."""
    _, retriever = fresh(FAN, max_relations=1, page_limit=2)
    result = await retriever.traverse(READER, traversal())
    assert (result.outcome, len(result.relations)) == (TraversalOutcome.RELATION_LIMIT, 2)


async def test_조회와_항목_상한에_함께_닿으면_조회_상한이_사유로_남습니다() -> None:
    """종료 사유는 관측 라벨이 됩니다. 둘이 함께 닿았을 때 어느 쪽이 남는지가 흔들리면
    같은 상황이 배포마다 다른 상한으로 보입니다."""
    _, retriever = fresh(CHAIN, max_reads=1, max_items=1)
    result = await retriever.traverse(READER, traversal())
    assert result.outcome is TraversalOutcome.READ_LIMIT


WIDE = FakeKnowledgeGraph(tuple(item(1000 + index) for index in range(45)), ())


async def test_넓은_frontier_는_서버_상한_이하의_조각으로_나눠_읽습니다() -> None:
    graph, retriever = fresh(WIDE)
    await retriever.traverse(READER, traversal(start=WIDE.items))
    assert [len(query.frontier) for query in graph.queries] == [20, 20, 5]


async def test_서버가_frontier_예산_초과로_거절하면_반으로_나눠_다시_읽습니다() -> None:
    graph, retriever = fresh(replace(WIDE, max_frontier=10))
    await retriever.traverse(READER, traversal(start=WIDE.items[:20]))
    assert [len(query.frontier) for query in graph.queries] == [20, 10, 10]


async def test_항목_하나짜리_조각까지_거절되면_실패로_올립니다() -> None:
    _, retriever = fresh(replace(WIDE, max_frontier=0))
    with pytest.raises(KnowledgeReadError):
        await retriever.traverse(READER, traversal(start=WIDE.items[:2]))


async def test_가장_넓은_frontier_와_조각_수를_결과에_남깁니다() -> None:
    _, retriever = fresh(WIDE)
    result = await retriever.traverse(READER, traversal(start=WIDE.items))
    assert (result.widest_frontier, result.chunks) == (45, 3)


async def test_서버_상한과_같은_frontier_는_한_번에_읽습니다() -> None:
    graph, retriever = fresh(WIDE)
    await retriever.traverse(READER, traversal(start=WIDE.items[:20]))
    assert [len(query.frontier) for query in graph.queries] == [20]


async def test_서버_상한보다_하나_많은_frontier_는_두_조각으로_읽습니다() -> None:
    graph, retriever = fresh(WIDE)
    await retriever.traverse(READER, traversal(start=WIDE.items[:21]))
    assert [len(query.frontier) for query in graph.queries] == [20, 1]


async def test_조각_경계를_넘는_관계는_양쪽_조각에서_와도_하나만_남깁니다() -> None:
    graph = replace(WIDE, relations=(relation(2000, WIDE.items[0], WIDE.items[20]),))
    _, retriever = fresh(graph)
    result = await retriever.traverse(
        READER, traversal(start=WIDE.items[:21], direction=TraversalDirection.BOTH)
    )
    assert len(result.relations) == 1


HUB = item(3000)


async def test_여러_조각이_같은_끝점을_가리키면_다음_단계에_한_번만_읽습니다() -> None:
    graph, retriever = fresh(
        FakeKnowledgeGraph(
            (*WIDE.items, HUB),
            tuple(relation(4000 + index, entry, HUB) for index, entry in enumerate(WIDE.items)),
        )
    )
    await retriever.traverse(READER, traversal(start=WIDE.items, depth=2))
    assert graph.queries[-1].frontier == (HUB.reference,)


async def test_좁혀_읽는_도중_조회_상한에_닿아도_서버_거절을_부분_결과로_가리지_않습니다() -> None:
    """서버는 예산 초과와 다른 형식 오류를 같은 400 으로 답합니다. 반으로 좁히는 동안 조회 상한에
    먼저 닿으면 형식 오류인지 가려지지 않았으므로, 조회 상한 부분 결과가 아니라 거절로 올립니다."""
    _, retriever = fresh(replace(WIDE, max_frontier=0), max_reads=3)
    with pytest.raises(KnowledgeReadError):
        await retriever.traverse(READER, traversal(start=WIDE.items[:20]))


async def test_거절된_조각의_앞쪽_반만_읽혀도_뒤쪽_반을_읽기_전_상한이면_거절을_올립니다() -> None:
    """뒤쪽 반에 형식 오류가 남아 있을 수 있어, 앞쪽 반의 성공으로 거절을 지우지 않습니다."""
    bad = replace(WIDE, rejected=frozenset({WIDE.items[15].reference}))
    _, retriever = fresh(bad, max_reads=2)
    with pytest.raises(KnowledgeReadError):
        await retriever.traverse(READER, traversal(start=WIDE.items[:20]))
