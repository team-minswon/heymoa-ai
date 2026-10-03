import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import httpx
import pytest
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import KnowledgeHandle
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.project_knowledge import build_read, build_summary
from tests.factories.chat import context
from tests.factories.policies import RENDERING

PROJECT = "0HZX2K7M9Q4AE"
ITEM = "0HZX2K7M9Q4AN"
FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/project_knowledge"
HANDLE = KnowledgeHandle(PROJECT, 4, ApprovedReferenceDto(parse_tsid(ITEM), 2))
"""fixture 의 항목입니다. 목록에 실릴 때 받는 번호(`K1`)로 상세를 부릅니다."""


def runtime(projects: tuple[str, ...] = (PROJECT,)) -> ToolRuntime[AgentContext]:
    ctx = context()
    ctx = replace(
        ctx,
        turn=replace(
            ctx.turn,
            project_ids=projects,
            workspace_id="0HZX2K7M9Q4AD",
            requested_by_user_id="0HZX2K7M9Q4AC",
        ),
    )
    # 리트리버가 목록을 실으며 매기는 번호입니다. 도구는 그 번호로만 부를 수 있습니다.
    ctx.references.projects.label_of(PROJECT)
    ctx.references.items.label_of(HANDLE)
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
        (build_read, "items", {"project": "P1"}),
        (build_read, "item", {"item": "K1"}),
        (build_summary, "summary", {"project": "P1"}),
    ],
)
async def test_runtime에서_실제_조회_어댑터로_권한_정보를_전달합니다(
    build: Callable[[ProjectKnowledge, RenderingLimits], BaseTool], name: str, args: dict[str, str]
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=(FIXTURES / f"{name}.json").read_bytes())

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        tool = build(HttpProjectKnowledge(client, "test"), RENDERING)
        properties = cast(type[BaseModel], tool.tool_call_schema).model_json_schema()["properties"]
        assert (
            "requested_by" not in properties
            and "workspace_id" not in properties
            and "runtime" not in properties
        )
        text = await tool.ainvoke({"runtime": runtime(), **args})
    assert json.loads(text)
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
        tool = build_read(
            HttpProjectKnowledge(client, "test"),
            RENDERING,
        )
        text = await tool.ainvoke({"project": "P1", "runtime": runtime(projects)})
    assert text.startswith("PROJECT_NOT_SELECTED:") and not calls


@pytest.mark.parametrize("status,code", [(403, "ACCESS_DENIED"), (503, "UNAVAILABLE")])
@pytest.mark.parametrize(
    "build,args",
    [
        (build_read, {"project": "P1"}),
        (build_read, {"item": "K1"}),
        (build_summary, {"project": "P1"}),
    ],
)
async def test_제공자_거절은_실패_artifact로_반환합니다(
    status: int,
    code: str,
    build: Callable[[ProjectKnowledge, RenderingLimits], BaseTool],
    args: dict[str, str],
) -> None:
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(status, text="Service Unavailable")),
    ) as client:
        tool = build(
            HttpProjectKnowledge(client, "test"),
            RENDERING,
        )
        message = await tool.ainvoke(
            {
                "type": "tool_call",
                "id": "k1",
                "name": tool.name,
                "args": {"runtime": runtime(), **args},
            }
        )
    assert message.artifact.failed is True and message.content.startswith(f"{code}:")


async def test_목록_이어_읽기가_충돌로_끝나면_일부만_확인했다고_밝히게_합니다() -> None:
    """첫 페이지만 보고 「없습니다」로 답한 실패입니다(conflict-list-continuation)."""
    conflict = {"success": False, "data": None, "error": {"code": "PROJECT_KNOWLEDGE_CONFLICT"}}
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(409, json=conflict)),
    ) as client:
        tool = build_read(HttpProjectKnowledge(client, "test"), RENDERING)
        text = await tool.ainvoke({"project": "P1", "after": "K1", "runtime": runtime()})
    assert text.startswith("CONFLICT:") and "목록을 끝까지 읽지 못했습니다" in text


async def test_상세_생략과_after를_함께_요청하면_HTTP_전에_실패합니다() -> None:
    calls: list[httpx.Request] = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("잘못된 범위나 페이지는 HTTP 전에 거절해야 합니다")

    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(unexpected),
    ) as client:
        tool = build_read(
            HttpProjectKnowledge(client, "test"),
            RENDERING,
        )
        ctx = runtime()
        ctx.context.references.relations.label_of(parse_tsid("0K9GVJT2C4Q1Z"))
        text = await tool.ainvoke(
            {"item": "K1", "runtime": ctx, "relation_limit": 0, "after_relation": "R1"}
        )
    assert text.startswith("INVALID_REQUEST:") and not calls


@pytest.mark.parametrize(
    "build,args",
    [
        (build_read, {"project": "P9"}),
        (build_read, {"item": "K9"}),
        (build_read, {"project": "P1", "after": "K9"}),
    ],
)
async def test_목록에_없는_번호는_HTTP_전에_거절합니다(
    build: Callable[[ProjectKnowledge, RenderingLimits], BaseTool], args: dict[str, str]
) -> None:
    """번호표 밖의 번호는 모델의 실수입니다. 서버에 묻지 않고 어디서 고를지 알립니다."""
    calls: list[httpx.Request] = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("모르는 번호는 HTTP 전에 거절해야 합니다")

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(unexpected)
    ) as client:
        tool = build(
            HttpProjectKnowledge(client, "test"),
            RENDERING,
        )
        text = await tool.ainvoke({"runtime": runtime(), **args})
    assert text.startswith("UNKNOWN_REFERENCE:") and not calls


async def test_다른_프로젝트의_항목_번호로는_이어_읽지_않습니다() -> None:
    """다른 프로젝트의 승인 버전과 id 가 이 프로젝트의 조회에 들어가면 항목을 빼먹거나 헛 CONFLICT 입니다."""
    calls: list[httpx.Request] = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("다른 프로젝트의 이어 읽기 번호는 HTTP 전에 거절해야 합니다")

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(unexpected)
    ) as client:
        tool = build_read(
            HttpProjectKnowledge(client, "test"),
            RENDERING,
        )
        ctx = runtime()
        ctx.context.references.items.label_of(
            KnowledgeHandle("0HZX2K7M9Q4AM", 4, ApprovedReferenceDto(parse_tsid(ITEM), 2))
        )
        text = await tool.ainvoke({"project": "P1", "after": "K2", "runtime": ctx})
    assert text.startswith("INVALID_REQUEST:") and not calls


@pytest.mark.parametrize(
    "args,path",
    [
        ({"project": "P1"}, f"/internal/v1/projects/{PROJECT}/knowledge/items"),
        ({"item": "K1"}, f"/internal/v1/projects/{PROJECT}/knowledge/items/{ITEM}"),
        (
            {"project": "P1", "item": "K1"},
            f"/internal/v1/projects/{PROJECT}/knowledge/items/{ITEM}",
        ),
    ],
)
async def test_항목_번호를_주면_상세를_안_주면_목록을_읽습니다(
    args: dict[str, str], path: str
) -> None:
    """목록과 상세는 같은 것을 다른 깊이로 읽습니다. 모델은 번호를 아는지만 보고 고릅니다."""
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        name = "item" if "item" in args else "items"
        return httpx.Response(200, content=(FIXTURES / f"{name}.json").read_bytes())

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        tool = build_read(HttpProjectKnowledge(client, "test"), RENDERING)
        await tool.ainvoke({"runtime": runtime(), **args})
    assert calls[0].url.path == path


async def test_프로젝트도_항목도_없으면_HTTP_전에_거절합니다() -> None:
    calls: list[httpx.Request] = []

    def unexpected(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("무엇을 읽을지 모르면 HTTP 전에 거절해야 합니다")

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(unexpected)
    ) as client:
        tool = build_read(HttpProjectKnowledge(client, "test"), RENDERING)
        text = await tool.ainvoke({"runtime": runtime()})
    assert text.startswith("INVALID_REQUEST:") and not calls


def test_승인_지식_도구는_읽기_요약_탐색_셋이다() -> None:
    """목록과 상세를 하나로 합쳤습니다. 다시 갈리면 모델이 고를 이름이 늘어납니다."""
    names = default_catalog(RENDERING).model_names({"project.knowledge"}, ())

    assert names == {
        "project_knowledge_read",
        "project_knowledge_summary",
        "project_knowledge_hop",
    }
