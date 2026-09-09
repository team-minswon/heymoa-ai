import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from langchain.tools import ToolRuntime

from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.project_knowledge import build_detail, build_list, build_summary
from tests.factories.chat import context
from tests.factories.policies import transport

PROJECT = "0HZX2K7M9Q4AE"
ITEM = "0HZX2K7M9Q4AN"
FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/project_knowledge"


def runtime(projects=(PROJECT,)):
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
async def test_runtime에서_실제_조회_어댑터로_권한_정보를_전달합니다(build, name, args):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, content=(FIXTURES / f"{name}.json").read_bytes())

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        deps = ToolDeps(
            search=None, external=transport(), knowledge=HttpProjectKnowledge(client, "test")
        )
        tool = build(deps, 4000)
        properties = tool.tool_call_schema.model_json_schema()["properties"]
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
async def test_선택_프로젝트_밖으로_조회하지_않습니다(projects):
    calls = []
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda request: calls.append(request)),
    ) as client:
        tool = build_list(
            ToolDeps(
                search=None, external=transport(), knowledge=HttpProjectKnowledge(client, "test")
            ),
            4000,
        )
        text = await tool.ainvoke({"project_id": PROJECT, "runtime": runtime(projects)})
    assert text == "PROJECT_NOT_SELECTED" and not calls


async def test_제공자_거절은_실패_artifact로_반환합니다():
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(lambda _: httpx.Response(403))
    ) as client:
        tool = build_list(
            ToolDeps(
                search=None, external=transport(), knowledge=HttpProjectKnowledge(client, "test")
            ),
            4000,
        )
        message = await tool.ainvoke(
            {
                "type": "tool_call",
                "id": "k1",
                "name": tool.name,
                "args": {"project_id": PROJECT, "runtime": runtime()},
            }
        )
    assert message.artifact.failed is True and message.content == "ACCESS_DENIED"


async def test_상세_생략과_after를_함께_요청하면_HTTP_전에_실패합니다():
    calls = []
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda request: calls.append(request)),
    ) as client:
        tool = build_detail(
            ToolDeps(
                search=None, external=transport(), knowledge=HttpProjectKnowledge(client, "test")
            ),
            4000,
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
    assert text == "INVALID_REQUEST" and not calls
