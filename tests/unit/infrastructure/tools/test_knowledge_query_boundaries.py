"""승인 지식의 원본 페이지·선택판·출처를 HTTP 경계에서 확인합니다."""

import asyncio
import json
from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.chat import context
from tests.factories.policies import RENDERING, tool_deps
from tests.unit.infrastructure.tools.test_heymoa_reads import PROJECT, _read
from tests.unit.infrastructure.tools.test_knowledge_query_reads import ITEM, REFERENCE, _source


@pytest.mark.parametrize("name", ["workspace_project_knowledge", "workspace_project_item"])
async def test_객체가_아닌_승인_응답은_빈_성공으로_바꾸지_않는다(name: str) -> None:
    args = {"project": "P1"} | ({"item": "K1"} if name.endswith("_item") else {})
    seen, result = await _read(name, args, [])

    assert (len(seen), result.failed, result.found) == (1, True, None)


@pytest.mark.parametrize("version", ["bad", -1, True])
async def test_손상된_승인_버전으로_K_번호를_반환하지_않는다(version: object) -> None:
    _, result = await _read(
        "workspace_project_item",
        {"project": "P1", "item": "K1"},
        _source() | {"approvalVersion": version},
    )

    assert result.failed


@pytest.mark.parametrize("position", [{}, {"nextAfterId": None}])
async def test_다음_위치_없는_부분_출처를_정상_페이지로_반환하지_않는다(
    position: dict[str, Any],
) -> None:
    page = _source()
    page["origins"] = {"items": [], "hasMore": True, **position}
    _, result = await _read("workspace_project_item", {"project": "P1", "item": "K1"}, page)

    assert result.failed


async def test_목록의_일부_참조가_손상되면_정상_부분결과로_숨기지_않는다() -> None:
    _, result = await _read(
        "workspace_project_knowledge",
        {"project": "P1"},
        {
            "approvalVersion": 4,
            "items": [{"reference": REFERENCE}, {"reference": {}}],
            "hasMore": False,
            "nextItemId": None,
        },
    )

    assert (result.failed, result.found) == (True, None)


def _graph(api: AgentApi) -> Any:
    tools = [
        spec.build(tool_deps(heymoa=api))
        for spec in tool_specs(RENDERING)
        if spec.model_name in {"workspace_project_knowledge", "workspace_project_item"}
    ]
    builder = StateGraph(ProviderState)
    builder.add_node("tools", ToolNode(tools, messages_key=PROVIDER_MESSAGES))
    builder.add_edge(START, "tools")
    return builder.compile()


async def _call(graph: Any, ctx: AgentContext, name: str, args: dict[str, Any]) -> ToolResult:
    out = await graph.ainvoke(
        {PROVIDER_MESSAGES: [AIMessage("", tool_calls=[{"name": name, "id": "c1", "args": args}])]},
        context=ctx,
    )
    result = ToolResult.from_artifact(out[PROVIDER_MESSAGES][-1].artifact)
    assert result is not None
    return result


async def test_목록에서_등록한_K로_원본과_독립_페이지를_같은_맥락에서_이어_읽는다() -> None:
    source = _source()
    source["evidence"]["items"][0].update(
        noteId="0N0TE00000001",
        atMs=0,
        speaker={
            "label": "S2",
            "userId": None,
            "guestId": "0GUEST0000001",
            "participantId": "0PART1C1PANT1",
            "name": "발언 손님",
        },
    )
    source["origins"]["items"][0].update(
        revision=2,
        kind="DECISION",
        content="출처의 확정 내용",
        noteTitle="출처 회의",
        approvedAt="2026-10-01T00:00:00Z",
        endedAt=None,
    )
    last = _source()
    for key in ("relations", "evidence", "origins"):
        last[key] = {"items": [], "hasMore": False, "nextAfterId": None}
    responses = iter(
        [
            {"approvalVersion": 4, "items": [source["item"]], "hasMore": True, "nextItemId": ITEM},
            source,
            last,
            {"approvalVersion": 4, "items": [], "hasMore": False, "nextItemId": None},
        ]
    )
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": next(responses), "error": None})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        ctx = context()
        ctx = replace(
            ctx,
            turn=replace(ctx.turn, requested_by_user_id="0HZX2K7M9Q4AC", turn_id="0K9GVJT2C4Q2A"),
        )
        ctx.references.projects.label_of(PROJECT)
        graph = _graph(AgentApi(client, "token", None))
        first = await _call(
            graph, ctx, "workspace_project_knowledge", {"project": "P1", "limit": 1}
        )
        detail = await _call(graph, ctx, "workspace_project_item", {"project": "P1", "item": "K1"})
        tail = await _call(
            graph,
            ctx,
            "workspace_project_item",
            {
                "project": "P1",
                "item": "K1",
                "after_relation_id": "0RE1AT10N0001",
                "after_evidence_id": "0EV1DENCE0001",
                "after_source_item_id": "0S0RCE0000001",
            },
        )
        final = await _call(
            graph,
            ctx,
            "workspace_project_knowledge",
            {
                "project": "P1",
                "limit": 1,
                "approval_version": 4,
                "after_item_id": ITEM,
            },
        )

    raw = json.loads(detail.text)
    guards = {"requestedBy": "0HZX2K7M9Q4AC", "turnId": "0K9GVJT2C4Q2A"}
    assert (
        json.loads(first.text)["references"],
        raw["evidence"],
        raw["origins"],
        json.loads(tail.text)["pagePositions"],
        final.found,
        [dict(request.url.params) for request in seen],
    ) == (
        {"K1": REFERENCE},
        source["evidence"],
        source["origins"],
        {
            key: {"hasMore": False, "nextAfterId": None}
            for key in ("relations", "evidence", "origins")
        },
        0,
        [
            guards | {"limit": "1"},
            guards | {"approvalVersion": "4", "revision": "3"},
            guards
            | {
                "approvalVersion": "4",
                "revision": "3",
                "afterRelationId": "0RE1AT10N0001",
                "afterEvidenceId": "0EV1DENCE0001",
                "afterSourceItemId": "0S0RCE0000001",
            },
            guards | {"limit": "1", "approvalVersion": "4", "afterItemId": ITEM},
        ],
    )


async def test_긴_앞쪽_출처_뒤의_세_페이지_위치도_정규화_후_남긴다() -> None:
    page = _source()
    page["origins"]["items"][0]["content"] = "긴 출처 원문" * RENDERING.tool_result_chars
    page = {"origins": page.pop("origins"), **page}
    _, result = await _read("workspace_project_item", {"project": "P1", "item": "K1"}, page)
    shown = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(
            content=result.text,
            artifact=result,
            name="workspace_project_item",
            tool_call_id="c1",
        ),
    )

    assert isinstance(shown.content, str)
    positions = json.JSONDecoder().raw_decode(
        shown.content.split('"pagePositions"', 1)[1].partition(":")[2].lstrip()
    )[0]
    assert (positions, '"revision": 3' in shown.content) == (
        {
            "relations": {"hasMore": True, "nextAfterId": "0RE1AT10N0001"},
            "evidence": {"hasMore": True, "nextAfterId": "0EV1DENCE0001"},
            "origins": {"hasMore": True, "nextAfterId": "0S0RCE0000001"},
        },
        True,
    )


async def test_원본_HTTP_취소는_실패_페이지나_추가_조회로_바꾸지_않는다() -> None:
    entered, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    seen: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return httpx.Response(200, json={"success": True, "data": _source(), "error": None})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        graph, ctx = _graph(AgentApi(client, "token", None)), context()
        ctx.references.projects.label_of(PROJECT)
        pending = asyncio.create_task(
            _call(graph, ctx, "workspace_project_item", {"project": "P1", "item": ITEM})
        )
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)

    assert (len(seen), cancelled.is_set()) == (1, True)


@pytest.mark.parametrize(
    "selection",
    [
        {"after_relation_id": "0RE1AT10N0001", "approval_version": 4},
        {"after_evidence_id": "0EV1DENCE0001", "revision": 3},
        {"after_source_item_id": "0S0RCE0000001"},
    ],
)
async def test_raw_ID의_어느_위치든_승인판과_revision이_없으면_추가_조회하지_않는다(
    selection: dict[str, Any],
) -> None:
    seen, result = await _read(
        "workspace_project_item", {"project": "P1", "item": ITEM, **selection}, _source()
    )

    assert (seen, result.failed) == ([], True)


async def test_빈_출처라도_유효한_다음_위치가_있으면_검사창을_보존한다() -> None:
    page = _source()
    page["origins"] = {"items": [], "hasMore": True, "nextAfterId": "0S0RCE0000001"}
    _, result = await _read("workspace_project_item", {"project": "P1", "item": "K1"}, page)

    assert (result.failed, json.loads(result.text)["origins"]) == (False, page["origins"])
