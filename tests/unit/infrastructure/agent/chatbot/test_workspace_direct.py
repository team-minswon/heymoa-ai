"""업무 조건 하나로 읽는 질문은 탐색 보고 없이 원본 결과로 답합니다."""

import httpx
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import ToolStarted
from heymoa.infrastructure.server.agent_api import AgentApi
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import _call, _runner


async def test_할_일_한번_조회로_보고_위임_없이_답할_근거를_받는다() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "tasks": [],
                    "totalCount": 0,
                    "counts": {"open": 0, "completed": 0, "cancelled": 0},
                    "hasMore": False,
                    "nextDue": None,
                    "nextTaskId": None,
                },
                "error": None,
            },
        )

    model = ScriptedModel(
        replies=[
            AIMessage(
                "내 할 일을 확인할게요.",
                tool_calls=[_call("workspace_search_tasks", {"assignee": "me"}, "t1")],
            ),
            AIMessage("담당하신 할 일이 없습니다."),
        ]
    )
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(answer)
    ) as client:
        runner = _runner({"chat/base": model}, heymoa=AgentApi(client, "token", None))
        async with runner.session(
            turn(message="내 할 일이 몇 개예요?", note_ids=()), ToolCredentialsDto({})
        ) as session:
            events = [event async for event in session.stream()]

    assert (
        model.calls,
        [event.tool for event in events if isinstance(event, ToolStarted)],
        [request.url.path for request in seen],
        any(
            isinstance(message, ToolMessage) and '"totalCount": 0' in str(message.content)
            for message in model.prompts[-1]
        ),
    ) == (
        2,
        ["workspace.search_tasks"],
        [f"/internal/v2/workspaces/{turn().workspace_id}/query/tasks"],
        True,
    )
