"""직결·탐색·provider가 같은 페이지의 작은 한도를 실행하고 잘림을 전달하는지 확인합니다."""

import json

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.result import ToolResult
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.agent.chatbot.test_explorers import _call, _report, _runner


@pytest.mark.parametrize("lane", ["direct", "explorer", "provider"])
async def test_같은_갈래에서_잘린_페이지의_기존_위치를_유지해_한도만_줄여_읽는다(lane: str) -> None:
    args = {
        "assignee": "me",
        "status": "OPEN",
        "after_task_id": "0TASK00000001",
        "after_due": "2026-10-20",
        "limit": 50,
    }
    calls = [
        AIMessage(
            "", tool_calls=[_call("workspace_search_tasks", args | {"limit": limit}, f"r{limit}")]
        )
        for limit in (50, 1)
    ]
    done = AIMessage("확인한 범위를 답합니다.")
    consumer = ScriptedModel(replies=[*calls, done])
    models = {"chat/base": consumer}
    if lane == "explorer":
        handoff = _call("workspace_explore", {"question": "내 업무", "goal": "업무 확인"}, "o1")
        models["chat/base"] = ScriptedModel(replies=[AIMessage("", tool_calls=[handoff]), done])
        consumer = ScriptedModel(
            replies=[*calls, _report(target="workspace", refs=[], exhausted=False)]
        )
        models["explorers/workspace"] = consumer
    elif lane == "provider":
        handoff = _call("handoff_heymoa", {"intent": "tasks", "task": "내 업무 확인"}, "o1")
        models["chat/base"] = ScriptedModel(replies=[AIMessage("", tool_calls=[handoff]), done])
        models["providers/heymoa"] = consumer
    short = {"taskId": "0TASK00000002", "content": "첫 업무"}
    long = {"taskId": "0TASK00000003", "content": "긴 업무" * RENDERING.tool_result_chars}
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        large = request.url.params.get("limit") == "50"
        return httpx.Response(
            200,
            json={
                "success": True,
                "error": None,
                "data": {
                    "tasks": [short, long] if large else [short],
                    "totalCount": 2,
                    "counts": {"open": 2, "completed": 0, "cancelled": 0},
                    "hasMore": True,
                    "nextTaskId": long["taskId"] if large else short["taskId"],
                    "nextDue": "2026-10-31",
                },
            },
        )

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        runner = _runner(models, heymoa=AgentApi(client, "token", None))
        async with runner.session(turn(), ToolCredentialsDto({})) as session:
            _ = [event async for event in session.stream()]
    answers = [
        message
        for message in consumer.prompts[-1]
        if isinstance(message, ToolMessage) and message.name == "workspace_search_tasks"
    ]
    results = [ToolResult.from_artifact(message.artifact) for message in answers]
    assert (
        [dict(request.url.params) for request in seen],
        [message.status for message in answers],
        [
            (result.found, bool(result.notice), result.text == message.content)
            for message, result in zip(answers, results, strict=True)
            if result is not None
        ],
        len(str(answers[0].content)) < len(json.dumps([short, long], ensure_ascii=False)),
        '"nextTaskId": "0TASK00000003"' in str(answers[0].content),
        "</evidence>\n<notice>\n" in str(answers[0].content),
    ) == (
        [
            {
                "assignee": "me",
                "status": "OPEN",
                "afterTaskId": "0TASK00000001",
                "afterDue": "2026-10-20",
                "limit": str(limit),
            }
            for limit in (50, 1)
        ],
        ["success", "success"],
        [(2, True, True), (1, False, True)],
        True,
        True,
        True,
    )
