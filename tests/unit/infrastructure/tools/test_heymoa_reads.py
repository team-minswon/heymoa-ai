"""heymoa 읽기 도구: 대화의 번호를 id 로 풀어 경로에 싣고, 조건을 server 쿼리 이름으로 옮깁니다."""

import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.heymoa.reads import UNKNOWN_REFERENCE
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.chat import WORKSPACE_ID, context
from tests.factories.policies import RENDERING, tool_deps

NOTE = "0N0TE00000001"
PROJECT = "0PR0JECT00001"


async def _read(
    name: str,
    args: dict[str, Any],
    body: dict[str, Any] | None = None,
    response: httpx.Response | None = None,
) -> tuple[list[httpx.Request], ToolResult]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if response is not None:
            return response
        data = body if body is not None else {"tasks": [{"taskId": "0TASK00000001"}]}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler)),
        "token",
        None,
    )
    turn_context: AgentContext = context()
    turn_context.references.notes.label_of(NOTE)
    turn_context.references.projects.label_of(PROJECT)
    tools = [s.build(tool_deps(heymoa=api)) for s in tool_specs(RENDERING) if s.model_name == name]
    builder = StateGraph(ProviderState)
    builder.add_node("tools", ToolNode(tools, messages_key=PROVIDER_MESSAGES))
    builder.add_edge(START, "tools")
    call = {"id": "c1", "name": name, "args": args}
    out = await builder.compile().ainvoke(  # type: ignore[call-overload]
        {PROVIDER_MESSAGES: [AIMessage("", tool_calls=[call])]}, context=turn_context
    )
    result = ToolResult.from_artifact(out[PROVIDER_MESSAGES][-1].artifact)
    assert result is not None
    return seen, result


async def test_회의록_번호를_id_로_풀어_경로에_싣는다() -> None:
    seen, _ = await _read("workspace_meeting_review", {"note": "N1"})

    assert seen[0].url.path == f"/internal/v1/notes/{NOTE}/meeting-review"


async def test_이_대화에_없는_번호면_읽지_않는다() -> None:
    seen, result = await _read("workspace_meeting_review", {"note": "N9"})

    assert (seen, result.text) == ([], UNKNOWN_REFERENCE)


async def test_할_일_찾기_조건을_server_쿼리로_옮기고_건수를_센다() -> None:
    seen, result = await _read(
        "workspace_search_tasks", {"project": "P1", "assignee": "none", "overdue": True}
    )

    assert (seen[0].url.path, dict(seen[0].url.params), result.found) == (
        f"/internal/v2/workspaces/{WORKSPACE_ID}/query/tasks",
        {
            "assignee": "none",
            "overdue": "true",
            "projectId": PROJECT,
        },
        1,
    )


async def test_할_일_다음_페이지는_조건과_한도_기한_위치를_함께_보낸다() -> None:
    seen, _ = await _read(
        "workspace_search_tasks",
        {
            "project": "P1",
            "status": "OPEN",
            "assignee": "me",
            "limit": 7,
            "after_task_id": "0TASK00000001",
            "after_due": "2026-10-31",
        },
    )

    assert dict(seen[0].url.params) == {
        "projectId": PROJECT,
        "status": "OPEN",
        "assignee": "me",
        "limit": "7",
        "afterTaskId": "0TASK00000001",
        "afterDue": "2026-10-31",
    }


async def test_할_일_기한_없는_커서는_날짜를_만들지_않는다() -> None:
    seen, _ = await _read("workspace_search_tasks", {"after_task_id": "0TASK00000001", "limit": 2})

    assert dict(seen[0].url.params) == {"afterTaskId": "0TASK00000001", "limit": "2"}


async def test_할_일_빈_페이지도_필터를_보존하고_확인한_영건으로_보고한다() -> None:
    seen, result = await _read(
        "workspace_search_tasks",
        {"due_before": "2026-10-31", "due_missing": False, "overdue": False},
        {
            "tasks": [],
            "totalCount": 0,
            "counts": {"open": 0, "completed": 0, "cancelled": 0},
            "hasMore": False,
            "nextDue": None,
            "nextTaskId": None,
        },
    )

    assert (dict(seen[0].url.params), result.failed, result.found) == (
        {"dueBefore": "2026-10-31", "dueMissing": "false", "overdue": "false"},
        False,
        0,
    )


@pytest.mark.parametrize(
    ("status", "code"), [(400, "BAD_REQUEST"), (403, "AGENT_SCOPE_DENIED"), (503, "UNAVAILABLE")]
)
async def test_할_일_페이지_오류는_빈_목록_성공으로_바꾸지_않는다(status: int, code: str) -> None:
    response = httpx.Response(
        status, json={"success": False, "data": None, "error": {"code": code, "message": "거절"}}
    )
    _, result = await _read(
        "workspace_search_tasks", {"after_due": "2026-10-31"}, response=response
    )

    assert (result.failed, result.found) == (True, None)


async def test_할_일_전체_수와_다음_위치는_본문_잘림_앞에_남긴다() -> None:
    page = {
        "tasks": [{"taskId": "0TASK00000001", "content": "본문" * RENDERING.tool_result_chars}],
        "totalCount": 19,
        "counts": {"open": 19, "completed": 0, "cancelled": 0},
        "hasMore": True,
        "nextDue": None,
        "nextTaskId": "0TASK00000001",
    }
    _, result = await _read("workspace_search_tasks", {"limit": 1}, page)
    shown = default_catalog(RENDERING).clamp_result("workspace_search_tasks", result.text)

    assert (
        json.loads(result.text) == page,
        '"totalCount": 19' in shown,
        '"hasMore": true' in shown,
        '"nextDue": null' in shown,
        '"nextTaskId": "0TASK00000001"' in shown,
        len(shown) < len(result.text),
    ) == (True, True, True, True, True, True)


async def test_검토_요약을_읽는다() -> None:
    seen, _ = await _read("workspace_meeting_review_summary", {"note": "N1"})

    assert seen[0].url.path == f"/internal/v1/notes/{NOTE}/meeting-review/summary"


async def test_회의_사이_연결은_프로젝트_경로에_회의록을_쿼리로_싣는다() -> None:
    seen, _ = await _read("workspace_meeting_links", {"project": "P1", "note": "N1"})

    assert (seen[0].url.path, seen[0].url.params.get("noteId")) == (
        f"/internal/v1/projects/{PROJECT}/meeting-links",
        NOTE,
    )
