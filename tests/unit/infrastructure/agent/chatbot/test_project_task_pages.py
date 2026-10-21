"""프로젝트 업무도 제한 페이지로 읽고 구형 전체 조회는 실행하지 않습니다."""

from dataclasses import replace

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.infrastructure.server.agent_api import AgentApi
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    _call,
    _orchestrator,
    _report,
    _runner,
    _turn,
)

PROJECT = "0PR0JECT00001"


async def test_구형_전체_업무_호출은_실행하지_않고_실패를_답한다() -> None:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": {"tasks": []}, "error": None})

    delegation = _call(
        "workspace_explore", {"question": "프로젝트 업무 전부", "goal": "프로젝트 업무 목록"}, "o1"
    )
    explorer = ScriptedModel(
        replies=[
            AIMessage(
                "", tool_calls=[_call("workspace_project_tasks", {"project": PROJECT}, "e1")]
            ),
            AIMessage("사용할 수 없는 도구입니다."),
        ]
    )
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        await _turn(
            _runner(
                {"chat/base": _orchestrator(delegation), "explorers/workspace": explorer},
                heymoa=AgentApi(client, "token", None),
            )
        )

    answers = [m for m in explorer.prompts[-1] if isinstance(m, ToolMessage)]
    assert (seen, [(m.tool_call_id, m.status) for m in answers]) == ([], [("e1", "error")])


@pytest.mark.parametrize("lane", ["direct", "explorer"])
async def test_프로젝트_전체_업무는_조건과_한도를_유지해_끝_페이지까지_읽는다(lane: str) -> None:
    seen: list[httpx.Request] = []
    task_ids = [f"{index:013d}" for index in range(1, 4)]

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        last = request.url.params.get("afterTaskId") == task_ids[1]
        return httpx.Response(
            200,
            json={
                "success": True,
                "error": None,
                "data": {
                    "tasks": [
                        {"taskId": each, "content": f"업무{each[-1]}"}
                        for each in (task_ids[2:] if last else task_ids[:2])
                    ],
                    "totalCount": 3,
                    "counts": {"open": 3, "completed": 0, "cancelled": 0},
                    "hasMore": not last,
                    "nextTaskId": None if last else task_ids[1],
                    "nextDue": None,
                },
            },
        )

    args = {"project": PROJECT, "limit": 2}
    reads = [
        AIMessage("", tool_calls=[_call("workspace_search_tasks", args, "t1")]),
        AIMessage(
            "",
            tool_calls=[
                _call("workspace_search_tasks", args | {"after_task_id": task_ids[1]}, "t2")
            ],
        ),
    ]
    consumer = ScriptedModel(replies=[*reads, AIMessage("업무 3개를 확인했습니다.")])
    models = {"chat/base": consumer}
    if lane == "explorer":
        delegation = _call(
            "workspace_explore",
            {"question": "프로젝트 업무 전부", "goal": "프로젝트 업무 목록"},
            "o1",
        )
        models["chat/base"] = _orchestrator(delegation)
        consumer = ScriptedModel(
            replies=[*reads, _report(target="workspace", refs=[], fact="업무 3개", exhausted=True)]
        )
        models["explorers/workspace"] = consumer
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
    query = {
        "requestedBy": "0USER00000001",
        "turnId": "0TURN00000001",
        "projectId": PROJECT,
        "limit": "2",
    }
    assert (
        [request.url.path for request in seen],
        [dict(request.url.params) for request in seen],
        [m.status for m in answers],
        ['"totalCount": 3' in str(m.content) for m in answers],
        '"hasMore": true' in str(answers[0].content),
        '"nextTaskId": "0000000000002"' in str(answers[0].content),
        '"hasMore": false' in str(answers[1].content),
        "업무3" in str(answers[1].content),
    ) == (
        [f"/internal/v2/workspaces/{chat_turn.workspace_id}/query/tasks"] * 2,
        [query, query | {"afterTaskId": task_ids[1]}],
        ["success", "success"],
        [True, True],
        True,
        True,
        True,
        True,
    )
