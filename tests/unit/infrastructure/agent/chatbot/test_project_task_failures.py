"""프로젝트 업무의 남은 페이지를 못 읽어도 첫 근거와 실패 범위를 구분합니다."""

from dataclasses import replace

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.result import ToolResult
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    _call,
    _orchestrator,
    _report,
    _runner,
    _turn,
)
from tests.unit.infrastructure.agent.chatbot.test_project_task_pages import PROJECT


@pytest.mark.parametrize("lane", ["direct", "provider"])
async def test_루트와_provider도_구형_전체_업무를_HTTP없이_명시적으로_거절한다(lane: str) -> None:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": {"tasks": []}, "error": None})

    consumer = ScriptedModel(
        replies=[
            AIMessage(
                "", tool_calls=[_call("workspace_project_tasks", {"project": PROJECT}, "t1")]
            ),
            AIMessage("확인하지 못했습니다."),
        ]
    )
    models = {"chat/base": consumer}
    if lane == "provider":
        handoff = _call("handoff_heymoa", {"intent": "tasks", "task": "프로젝트 업무 확인"}, "o1")
        models = {"chat/base": _orchestrator(handoff), "providers/heymoa": consumer}
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        await _turn(_runner(models, heymoa=AgentApi(client, "token", None)))

    answers = [m for m in consumer.prompts[-1] if isinstance(m, ToolMessage)]
    assert (seen, [(m.tool_call_id, m.status, bool(m.content)) for m in answers]) == (
        [],
        [("t1", "error", True)],
    )


@pytest.mark.parametrize("lane", ["direct", "explorer"])
@pytest.mark.parametrize(("status", "code"), [(403, "AGENT_SCOPE_DENIED"), (503, "UNAVAILABLE")])
async def test_다음_업무_페이지의_거절과_장애는_첫_부분_근거를_지우거나_전건으로_바꾸지_않는다(
    lane: str, status: int, code: str
) -> None:
    seen: list[httpx.Request] = []
    task_id = "0TASK00000001"
    due = "2026-10-20"

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "afterTaskId" in request.url.params:
            return httpx.Response(
                status,
                json={"success": False, "data": None, "error": {"code": code, "message": "거절"}},
            )
        return httpx.Response(
            200,
            json={
                "success": True,
                "error": None,
                "data": {
                    "tasks": [{"taskId": task_id, "content": "첫 페이지의 확인된 업무"}],
                    "totalCount": 3,
                    "counts": {"open": 3, "completed": 0, "cancelled": 0},
                    "hasMore": True,
                    "nextTaskId": task_id,
                    "nextDue": due,
                },
            },
        )

    args = {"project": PROJECT, "limit": 1, "status": "OPEN", "assignee": "me"}
    reads = [
        AIMessage("", tool_calls=[_call("workspace_search_tasks", args, "t1")]),
        AIMessage(
            "",
            tool_calls=[
                _call(
                    "workspace_search_tasks",
                    args | {"after_task_id": task_id, "after_due": due},
                    "t2",
                )
            ],
        ),
    ]
    consumer = ScriptedModel(replies=[*reads, AIMessage("나머지 업무는 확인하지 못했습니다.")])
    models = {"chat/base": consumer}
    if lane == "explorer":
        handoff = _call("workspace_explore", {"question": "업무 전부", "goal": "업무 확인"}, "o1")
        consumer = ScriptedModel(
            replies=[
                *reads,
                _report(
                    target="workspace",
                    refs=[],
                    certainty="partial",
                    missing=["남은 업무"],
                    exhausted=True,
                ),
            ]
        )
        models = {"chat/base": _orchestrator(handoff), "explorers/workspace": consumer}
    chat_turn = replace(
        turn(message="프로젝트 업무 전부", note_ids=()),
        requested_by_user_id="0USER00000001",
        turn_id="0TURN00000001",
    )
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        runner = _runner(models, heymoa=AgentApi(client, "token", None))
        async with runner.session(chat_turn, ToolCredentialsDto({})) as session:
            _ = [event async for event in session.stream()]

    answers = [m for m in consumer.prompts[-1] if isinstance(m, ToolMessage)]
    results = [ToolResult.from_artifact(m.artifact) for m in answers]
    query = {
        "requestedBy": "0USER00000001",
        "turnId": "0TURN00000001",
        "projectId": PROJECT,
        "limit": "1",
        "status": "OPEN",
        "assignee": "me",
    }
    assert (
        [request.url.path for request in seen],
        [dict(request.url.params) for request in seen],
        [(m.tool_call_id, m.status) for m in answers],
        [(r.failed, r.found) for r in results if r is not None],
        "첫 페이지의 확인된 업무" in str(answers[0].content),
        '"totalCount": 3' in str(answers[0].content),
        '"hasMore": true' in str(answers[0].content),
        bool(answers[1].content),
    ) == (
        [f"/internal/v2/workspaces/{chat_turn.workspace_id}/query/tasks"] * 2,
        [query, query | {"afterTaskId": task_id, "afterDue": due}],
        [("t1", "success"), ("t2", "error")],
        [(False, 1), (True, None)],
        True,
        True,
        True,
        True,
    )
