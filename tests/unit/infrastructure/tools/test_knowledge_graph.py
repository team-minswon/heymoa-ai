import json
from dataclasses import replace
from typing import Any
from unittest.mock import Mock

from langchain.tools import ToolRuntime

from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.application.services.turn_references import KnowledgeHandle
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.knowledge_graph import build_traverse
from tests.factories.chat import context
from tests.factories.policies import RENDERING, transport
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


def runtime(projects: tuple[str, ...] = (str(PROJECT),)) -> ToolRuntime[AgentContext]:
    ctx = context()
    ctx = replace(
        ctx,
        turn=replace(
            ctx.turn,
            project_ids=projects,
            workspace_id=str(READER.workspace_id),
            requested_by=str(READER.requested_by),
        ),
    )
    # 리트리버가 목록을 실으며 매기는 번호입니다. TASK 가 K1 입니다.
    for each in (TASK, DECISION, ISSUE):
        ctx.references.items.label_of(KnowledgeHandle(str(PROJECT), 4, each.reference))
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="g1",
        store=None,
    )


def deps(graph: FakeKnowledgeGraph, limits: KnowledgeGraphPolicy | None = None) -> ToolDeps:
    return ToolDeps(
        search=Mock(spec=TranscriptSearch),
        external=transport(),
        graph=GraphRetriever(graph, limits or policy()),
    )


def args(**overrides: Any) -> dict[str, Any]:
    return {"start": ["K1"], "depth": 2, "runtime": runtime(), **overrides}


async def test_시작_항목에서_depth_만큼_읽어_항목과_관계를_돌려줍니다() -> None:
    message = await build_traverse(deps(GRAPH), RENDERING).ainvoke(
        {"type": "tool_call", "id": "g1", "name": "project_knowledge_graph", "args": args(depth=3)}
    )

    body = json.loads(message.content)
    assert (
        body["outcome"],
        len(body["items"]),
        len(body["relations"]),
        message.artifact.found,
    ) == (
        "COMPLETE",
        3,
        2,
        3,
    )


async def test_정책_깊이를_넘는_요청은_거절하지_않고_잘린_결과로_돌려줍니다() -> None:
    text = await build_traverse(deps(GRAPH, policy(max_depth=1)), RENDERING).ainvoke(args())

    body = json.loads(text)
    assert (body["outcome"], body["unread"]) == ("DEPTH_LIMIT", ["K2"])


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
