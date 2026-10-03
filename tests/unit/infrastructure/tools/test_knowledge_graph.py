"""승인 지식 한 걸음(`project_knowledge_hop`)이 직접 관계만 읽고, 이웃을 찾는 것과 가까운 순서로 세우나."""

import asyncio
from dataclasses import replace
from typing import Any, cast

from langchain.tools import ToolRuntime

from heymoa.application.dto.project_analysis.input import ApprovedItemDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge_index import (
    KnowledgeScoreDto,
    ProjectKnowledgeRepository,
)
from heymoa.application.services.chat.chat_references import KnowledgeHandle
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.knowledge_graph import build_hop
from tests.factories.chat import context
from tests.factories.policies import RENDERING
from tests.unit.application.knowledge_graph.graph_double import (
    PROJECT,
    READER,
    FakeKnowledgeGraph,
    item,
    policy,
    relation,
)

START = item(1, content="출시일 결정")
NEAR, FAR, UNINDEXED, DEEP = (
    item(2, content="스토어 심사"),
    item(3, content="사무실 이전"),
    item(4, content="색인 없음"),
    item(5, content="두 걸음 밖"),
)
GRAPH = FakeKnowledgeGraph(
    (START, NEAR, FAR, UNINDEXED, DEEP),
    (
        relation(10, START, FAR),
        relation(11, START, UNINDEXED),
        relation(12, START, NEAR),
        relation(13, NEAR, DEEP),
    ),
)


class _Index:
    """질의와 항목의 의미 축을 정해 둔 색인입니다. 색인에 없는 항목은 축이 없습니다."""

    def __init__(self, semantic: dict[Tsid, float]) -> None:
        self._semantic = semantic
        self.asked: list[tuple[str, ...]] = []

    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        self.asked.append(queries)
        axes = tuple(
            KnowledgeScoreDto(each.reference, 0.0, self._semantic.get(each.reference.id))
            for each in GRAPH.items
        )
        return tuple(axes for _ in queries)


INDEX = cast(
    ProjectKnowledgeRepository,
    _Index({NEAR.reference.id: 0.9, FAR.reference.id: 0.1, START.reference.id: 1.0}),
)


def _runtime(known: tuple[ApprovedItemDto, ...] = (START,)) -> ToolRuntime[AgentContext]:
    ctx = context()
    ctx = replace(
        ctx,
        turn=replace(
            ctx.turn,
            project_ids=(str(PROJECT),),
            workspace_id=str(READER.workspace_id),
            requested_by_user_id=str(READER.requested_by),
        ),
    )
    for each in known:
        ctx.references.items.label_of(KnowledgeHandle(str(PROJECT), 4, each.reference))
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="h1",
        store=None,
    )


class _Knowledge:
    """현재 승인 버전의 항목을 돌려주는 읽기 대역입니다. 없는 항목은 서버처럼 `NOT_FOUND` 입니다."""

    def __init__(
        self,
        graph: FakeKnowledgeGraph,
        gone: frozenset[Tsid] = frozenset(),
        ended: frozenset[Tsid] = frozenset(),
    ) -> None:
        self._graph = graph
        self._gone = gone
        self._ended = ended

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        for each in self._graph.items:
            if each.reference.id == query.item_id and each.reference.id not in self._gone:
                item = replace(each, current=False) if each.reference.id in self._ended else each
                return KnowledgeItemDto(self._graph.approval_version, item, None, None)
        raise KnowledgeReadError(KnowledgeReadFailure.NOT_FOUND)


async def _hop(
    index: Any = INDEX,
    graph: FakeKnowledgeGraph = GRAPH,
    knowledge: _Knowledge | None = None,
    **args: Any,
) -> str:
    reads = cast(Any, knowledge or _Knowledge(graph))
    tool = build_hop(GraphRetriever(graph, policy()), reads, index, RENDERING)
    text: str = await tool.ainvoke(
        {"items": ["K1"], "looking_for": "출시 심사", "runtime": _runtime(), **args}
    )
    return text


def _neighbors(text: str) -> list[str]:
    """이웃 줄의 내용입니다. 줄 모양은 `- [K2] [DECISION] 내용 · 현재` 입니다."""
    return [
        line.split("] ", 2)[2].split(" · ")[0]
        for line in text.splitlines()
        if line.startswith("- [K")
    ]


async def test_이웃을_찾는_것과_가까운_순서로_세우고_색인에_없는_이웃은_뒤에_관계_순서로_둡니다() -> (
    None
):
    text = await _hop()

    assert _neighbors(text) == ["스토어 심사", "사무실 이전", "색인 없음"]


async def test_직접_관계만_읽어_두_걸음_밖_항목은_싣지_않습니다() -> None:
    graph = replace(GRAPH, queries=[])

    text = await _hop(graph=graph)

    assert ("두 걸음 밖" not in text, len(graph.queries)) == (True, 1)


async def test_정책_수를_넘는_이웃은_가까운_것만_싣고_전체_수를_밝힙니다() -> None:
    tool = build_hop(
        GraphRetriever(GRAPH, policy()),
        cast(Any, _Knowledge(GRAPH)),
        INDEX,
        RENDERING.model_copy(update={"hop_neighbors": 1}),
    )

    text = await tool.ainvoke({"items": ["K1"], "looking_for": "출시 심사", "runtime": _runtime()})

    assert (_neighbors(text), "3개 중" in text) == (["스토어 심사"], True)


async def test_색인이_없으면_관계_순서로_싣고_정렬하지_못했다고_알립니다() -> None:
    hop = build_hop(GraphRetriever(GRAPH, policy()), cast(Any, _Knowledge(GRAPH)), None, RENDERING)
    message = await hop.ainvoke(
        {
            "type": "tool_call",
            "id": "h1",
            "name": "project_knowledge_hop",
            "args": {"items": ["K1"], "looking_for": "출시 심사", "runtime": _runtime()},
        }
    )

    assert (_neighbors(message.content), message.artifact.notice != "") == (
        ["사무실 이전", "색인 없음", "스토어 심사"],
        True,
    )


async def test_목록에_없는_번호는_서버에_묻지_않습니다() -> None:
    graph = replace(GRAPH, queries=[])

    text = await _hop(graph=graph, items=["K9"])

    assert text.startswith("UNKNOWN_REFERENCE:") and not graph.queries


async def test_승인_버전이_바뀌면_현재_버전으로_맞춰_한_번_다시_읽습니다() -> None:
    """출발 항목은 이전 버전(4)으로 적혀 있고 서버는 이미 5 입니다. 그대로 끝내면 턴이 현재를 못 봅니다."""
    graph = replace(GRAPH, approval_version=5, queries=[])

    text = await _hop(graph=graph)

    assert (_neighbors(text), len(graph.queries)) == (
        ["스토어 심사", "사무실 이전", "색인 없음"],
        2,
    )


async def test_새_버전에서_사라진_출발_항목은_결과에_밝힙니다() -> None:
    graph = replace(GRAPH, approval_version=5, queries=[])

    text = await _hop(graph=graph, knowledge=_Knowledge(graph, frozenset({START.reference.id})))

    assert "확인하지 못했습니다" in text and not graph.queries[1:]


async def test_새_버전에서_끝난_출발_항목은_사라진_것처럼_밝힙니다() -> None:
    """끝난 항목은 404 가 아니라 current=false 로 옵니다. 출발에 남기면 그 항목을 지금 것으로 읽습니다."""
    graph = replace(GRAPH, approval_version=5, queries=[])

    text = await _hop(
        graph=graph, knowledge=_Knowledge(graph, ended=frozenset({START.reference.id}))
    )

    assert "확인하지 못했습니다" in text and not graph.queries[1:]


class _Unavailable(_Knowledge):
    """최신판 조회가 모두 실패합니다. 둘 이상이 함께 실패해도 도구 실패 한 줄이어야 합니다."""

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)


async def test_최신판_조회가_함께_실패해도_도구_실패로_답합니다() -> None:
    graph = replace(GRAPH, approval_version=5, queries=[])

    runtime = _runtime((START, NEAR))
    text = await _hop(
        graph=graph, knowledge=_Unavailable(graph), items=["K1", "K2"], runtime=runtime
    )

    assert text.startswith("UNAVAILABLE")


class _OneFailsOtherHangs(_Knowledge):
    """K1 은 바로 실패하고 나머지는 끝나지 않습니다. 기다리면 시험이 시간 상한에 걸립니다."""

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        if query.item_id == START.reference.id:
            raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
        await asyncio.sleep(3600)
        raise AssertionError("취소되어야 합니다")


async def test_최신판_조회_하나가_실패하면_나머지를_기다리지_않습니다() -> None:
    graph = replace(GRAPH, approval_version=5, queries=[])
    runtime = _runtime((START, NEAR))

    async with asyncio.timeout(2):
        text = await _hop(
            graph=graph, knowledge=_OneFailsOtherHangs(graph), items=["K1", "K2"], runtime=runtime
        )

    assert text.startswith("UNAVAILABLE")


async def test_새_버전에서_일부만_사라지면_사라진_출발_항목의_번호만_밝힙니다() -> None:
    """뺀 자리를 다른 번호로 옮겨 적으면 모델은 남은 항목을 못 읽은 것으로 압니다."""
    graph = replace(GRAPH, approval_version=5, queries=[])
    knowledge = _Knowledge(graph, frozenset({NEAR.reference.id}))

    text = await _hop(
        graph=graph, knowledge=knowledge, items=["K1", "K2"], runtime=_runtime((START, NEAR))
    )

    assert text.splitlines()[-1] == "출발 항목 K2 은 지금 승인 버전에 없어 확인하지 못했습니다."


async def test_새_버전에서_사라진_출발_항목은_다시_읽는_출발에서_뺍니다() -> None:
    """사라진 항목을 그대로 넘기면 서버가 다시 읽기를 거절하거나 지난 항목을 지금 것으로 돌려줍니다."""
    graph = replace(GRAPH, approval_version=5, queries=[])
    knowledge = _Knowledge(graph, frozenset({NEAR.reference.id}))

    await _hop(
        graph=graph, knowledge=knowledge, items=["K1", "K2"], runtime=_runtime((START, NEAR))
    )

    assert graph.queries[1].frontier == (START.reference,)


async def test_다시_읽는_사이에도_승인_버전이_바뀌면_더_쫓지_않고_바뀌었다고_답합니다() -> None:
    """버전이 계속 바뀌는 동안 다시 읽기를 이어 가면 한 걸음이 끝나지 않습니다."""
    graph = replace(GRAPH, approval_version=5, version_after_reads=1, queries=[])

    text = await _hop(graph=graph)

    assert ("그사이 바뀌어" in text, len(graph.queries)) == (True, 2)


class _SplitVersions(_Knowledge):
    """출발 항목마다 다른 승인 버전을 돌려줍니다. 최신판을 읽는 사이에 승인이 또 난 경우입니다."""

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        found = await super().read_item(reader, query)
        version = 6 if query.item_id == NEAR.reference.id else found.approval_version
        return replace(found, approval_version=version)


async def test_출발_항목의_최신판이_서로_다른_버전이면_다시_읽지_않고_바뀌었다고_답합니다() -> None:
    """한 버전으로 맞출 수 없는 출발로 다시 읽으면 서버가 또 충돌로 답하거나 섞인 결과가 옵니다."""
    graph = replace(GRAPH, approval_version=5, queries=[])

    text = await _hop(
        graph=graph,
        knowledge=_SplitVersions(graph),
        items=["K1", "K2"],
        runtime=_runtime((START, NEAR)),
    )

    assert ("그사이 바뀌어" in text, len(graph.queries)) == (True, 1)
