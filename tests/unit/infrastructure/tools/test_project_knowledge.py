import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import httpx
import pytest
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.project_knowledge import build_detail, build_list, build_summary
from tests.factories.chat import context
from tests.factories.policies import RENDERING, transport

PROJECT = "0HZX2K7M9Q4AE"
ITEM = "0HZX2K7M9Q4AN"
FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/project_knowledge"


def runtime(projects: tuple[str, ...] = (PROJECT,)) -> ToolRuntime[AgentContext]:
    ctx = context()
    ctx = replace(
        ctx,
        turn=replace(
            ctx.turn,
            project_ids=projects,
            workspace_id="0HZX2K7M9Q4AD",
            requested_by="0HZX2K7M9Q4AC",
        ),
    )
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="k1",
        store=None,
    )


@pytest.mark.parametrize(
    "build,name,args",
    [
        (build_list, "items", {}),
        (build_detail, "item", {"item_id": ITEM}),
        (build_summary, "summary", {}),
    ],
)
async def test_runtime에서_실제_조회_어댑터로_권한_정보를_전달합니다(
    build: Callable[[ToolDeps, RenderingLimits], BaseTool], name: str, args: dict[str, str]
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=(FIXTURES / f"{name}.json").read_bytes())

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        deps = ToolDeps(
            search=Mock(spec=TranscriptSearch),
            external=transport(),
            knowledge=HttpProjectKnowledge(client, "test"),
        )
        tool = build(deps, RENDERING)
        properties = cast(type[BaseModel], tool.tool_call_schema).model_json_schema()["properties"]
        assert (
            "requested_by" not in properties
            and "workspace_id" not in properties
            and "runtime" not in properties
        )
        text = await tool.ainvoke({"project_id": PROJECT, "runtime": runtime(), **args})
    assert json.loads(text)["approval_version"] == 4
    assert calls[0].url.params["workspaceId"] == "0HZX2K7M9Q4AD"
    assert calls[0].url.params["requestedBy"] == "0HZX2K7M9Q4AC"


@pytest.mark.parametrize("projects", [(), ("0HZX2K7M9Q4AN",)])
async def test_선택_프로젝트_밖으로_조회하지_않습니다(projects: tuple[str, ...]) -> None:
    calls: list[httpx.Request] = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("잘못된 범위나 페이지는 HTTP 전에 거절해야 합니다")

    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(unexpected),
    ) as client:
        tool = build_list(
            ToolDeps(
                search=Mock(spec=TranscriptSearch),
                external=transport(),
                knowledge=HttpProjectKnowledge(client, "test"),
            ),
            RENDERING,
        )
        text = await tool.ainvoke({"project_id": PROJECT, "runtime": runtime(projects)})
    assert text.startswith("PROJECT_NOT_SELECTED:") and not calls


@pytest.mark.parametrize("status,code", [(403, "ACCESS_DENIED"), (503, "UNAVAILABLE")])
@pytest.mark.parametrize(
    "build,args",
    [(build_list, {}), (build_detail, {"item_id": ITEM}), (build_summary, {})],
)
async def test_제공자_거절은_실패_artifact로_반환합니다(
    status: int,
    code: str,
    build: Callable[[ToolDeps, RenderingLimits], BaseTool],
    args: dict[str, str],
) -> None:
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(status, text="Service Unavailable")),
    ) as client:
        tool = build(
            ToolDeps(
                search=Mock(spec=TranscriptSearch),
                external=transport(),
                knowledge=HttpProjectKnowledge(client, "test"),
            ),
            RENDERING,
        )
        message = await tool.ainvoke(
            {
                "type": "tool_call",
                "id": "k1",
                "name": tool.name,
                "args": {"project_id": PROJECT, "runtime": runtime(), **args},
            }
        )
    assert message.artifact.failed is True and message.content.startswith(f"{code}:")


async def test_상세_생략과_after를_함께_요청하면_HTTP_전에_실패합니다() -> None:
    calls: list[httpx.Request] = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("잘못된 범위나 페이지는 HTTP 전에 거절해야 합니다")

    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(unexpected),
    ) as client:
        tool = build_detail(
            ToolDeps(
                search=Mock(spec=TranscriptSearch),
                external=transport(),
                knowledge=HttpProjectKnowledge(client, "test"),
            ),
            RENDERING,
        )
        text = await tool.ainvoke(
            {
                "project_id": PROJECT,
                "item_id": ITEM,
                "runtime": runtime(),
                "relation_limit": 0,
                "after_relation_id": ITEM,
                "approval_version": 4,
            }
        )
    assert text.startswith("INVALID_REQUEST:") and not calls
