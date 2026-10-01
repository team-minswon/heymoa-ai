import logging
from dataclasses import replace
from typing import Any, cast

import pytest
from langchain.tools import ToolRuntime

from heymoa.application.dto.project_analysis.input import ApprovedItem
from heymoa.application.dto.project_knowledge import (
    KnowledgeItem,
    KnowledgeItemRead,
    KnowledgeReader,
)
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.application.services.chat_references import KnowledgeHandle
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.knowledge_graph import build_traverse
from heymoa.infrastructure.tools.project_knowledge import build_read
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

TASK, DECISION, ISSUE = item(1), item(2), item(3)
GRAPH = FakeKnowledgeGraph(
    (TASK, DECISION, ISSUE), (relation(10, TASK, DECISION), relation(11, DECISION, ISSUE))
)


def runtime(
    projects: tuple[str, ...] = (str(PROJECT),),
    known: tuple[ApprovedItem, ...] = (TASK, DECISION, ISSUE),
) -> ToolRuntime[AgentContext]:
    ctx = context()
    ctx = replace(
        ctx,
        turn=replace(
            ctx.turn,
            project_ids=projects,
            workspace_id=str(READER.workspace_id),
            requested_by_user_id=str(READER.requested_by),
        ),
    )
    # 리트리버가 목록을 실으며 매기는 번호입니다. TASK 가 K1 입니다.
    for each in known:
        ctx.references.items.label_of(KnowledgeHandle(str(PROJECT), 4, each.reference))
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="g1",
        store=None,
    )


def deps(graph: FakeKnowledgeGraph, limits: KnowledgeGraphPolicy | None = None) -> GraphRetriever:
    return GraphRetriever(graph, limits or policy())


def args(**overrides: Any) -> dict[str, Any]:
    return {"start": ["K1"], "depth": 2, "runtime": runtime(), **overrides}


async def test_시작_항목에서_depth_만큼_읽어_항목과_관계를_돌려줍니다() -> None:
    message = await build_traverse(deps(GRAPH), RENDERING).ainvoke(
        {"type": "tool_call", "id": "g1", "name": "project_knowledge_graph", "args": args(depth=3)}
    )

    lines = message.content.splitlines()
    assert (
        lines[0].startswith("탐색 결과: COMPLETE"),
        sum(line.startswith("- [K") for line in lines),
        sum(line.startswith("- [R") for line in lines),
        message.artifact.found,
    ) == (True, 3, 2, 3)


async def test_정책_깊이를_넘는_요청은_거절하지_않고_잘린_결과로_돌려줍니다() -> None:
    text = await build_traverse(deps(GRAPH, policy(max_depth=1)), RENDERING).ainvoke(args())

    assert (text.startswith("탐색 결과: DEPTH_LIMIT"), "더 따라가지 못한 항목: [K2]" in text) == (
        True,
        True,
    )


async def test_선택_프로젝트_밖이면_서버에_묻지_않습니다() -> None:
    graph = replace(GRAPH, queries=[])

    text = await build_traverse(deps(graph), RENDERING).ainvoke(args(runtime=runtime(())))

    assert text.startswith("PROJECT_NOT_SELECTED:") and not graph.queries


async def test_목록에_없는_시작_번호는_HTTP_전에_실패합니다() -> None:
    graph = replace(GRAPH, queries=[])

    text = await build_traverse(deps(graph), RENDERING).ainvoke(args(start=["K9"]))

    assert text.startswith("UNKNOWN_REFERENCE:") and not graph.queries


async def test_같은_시작_항목을_두_번_적으면_HTTP_전에_실패합니다() -> None:
    graph = replace(GRAPH, queries=[])

    text = await build_traverse(deps(graph), RENDERING).ainvoke(args(start=["K1", "K1"]))

    assert text.startswith("INVALID_REQUEST:") and not graph.queries


@pytest.mark.parametrize(
    "other",
    [
        KnowledgeHandle(str(PROJECT), 5, ISSUE.reference),
        KnowledgeHandle("0HZX2K7M9Q4AE", 4, ISSUE.reference),
    ],
    ids=["승인 버전이 다름", "프로젝트가 다름"],
)
async def test_한_승인_버전_한_프로젝트가_아닌_시작은_HTTP_전에_실패합니다(
    other: KnowledgeHandle,
) -> None:
    """섞인 시작을 그대로 보내면 서버는 한 승인 버전으로만 읽어, 다른 쪽 항목이 조용히
    빠진 그래프가 사실처럼 돌아옵니다."""
    graph = replace(GRAPH, queries=[])
    ctx = runtime(known=(TASK,))
    label = ctx.context.references.items.label_of(other)

    text = await build_traverse(deps(graph), RENDERING).ainvoke(
        args(start=["K1", label], runtime=ctx)
    )

    assert text.startswith("INVALID_REQUEST:") and not graph.queries


async def test_섞인_시작은_어느_규칙에_걸렸는지_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    ctx = runtime(known=(TASK,))
    label = ctx.context.references.items.label_of(
        KnowledgeHandle(str(PROJECT), 5, DECISION.reference)
    )

    with caplog.at_level(logging.WARNING, logger="heymoa.infrastructure.tools"):
        await build_traverse(deps(GRAPH), RENDERING).ainvoke(args(start=["K1", label], runtime=ctx))

    assert "where=knowledge_graph.traverse_graph:" in caplog.text


async def test_목록에_없던_이웃_항목도_번호를_받아_상세로_이어_읽습니다() -> None:
    """탐색이 실은 끝점에 번호가 없으면 모델이 그 항목의 근거를 더 읽을 길이 없습니다.
    번호를 표가 되돌리므로 상세 조회는 그 항목의 id 와 승인 버전으로 나가야 합니다."""
    ctx = runtime(known=(TASK,))
    knowledge = _OneItem()

    text = await build_traverse(deps(GRAPH), RENDERING).ainvoke(args(depth=1, runtime=ctx))
    numbers = [line[3:].split("]")[0] for line in text.splitlines() if line.startswith("- [K")]
    await build_read(
        cast(ProjectKnowledge, knowledge),
        RENDERING,
    ).ainvoke({"item": numbers[-1], "runtime": ctx})

    assert (numbers, knowledge.asked[0].item_id, knowledge.asked[0].approval_version) == (
        ["K1", "K2"],
        DECISION.reference.id,
        4,
    )


class _OneItem:
    """상세 조회가 무엇을 물었는지만 남기는 창구입니다."""

    def __init__(self) -> None:
        self.asked: list[KnowledgeItemRead] = []

    async def read_item(self, reader: KnowledgeReader, query: KnowledgeItemRead) -> KnowledgeItem:
        self.asked.append(query)
        return KnowledgeItem(4, DECISION, None, None)
