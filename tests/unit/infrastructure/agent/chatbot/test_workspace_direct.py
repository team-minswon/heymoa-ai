"""업무 조건 하나로 읽는 질문은 탐색 보고 없이 원본 결과로 답합니다."""

from dataclasses import replace

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import ToolStarted
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.result import ToolResult
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import _call, _report, _runner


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


@pytest.mark.parametrize(("status", "code"), [(403, "AGENT_SCOPE_DENIED"), (503, "UNAVAILABLE")])
async def test_직접_읽기도_턴의_주체와_범위를_보내고_거절을_실패로_돌려준다(
    status: int, code: str
) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            status,
            json={"success": False, "data": None, "error": {"code": code, "message": "거절"}},
        )

    model = ScriptedModel(
        replies=[
            AIMessage(
                "", tool_calls=[_call("workspace_search_tasks", {"project": "0PR0JECT00001"}, "t1")]
            ),
            AIMessage("확인하지 못했습니다."),
        ]
    )
    chat_turn = replace(
        turn(project_ids=("0PR0JECT00001",)),
        requested_by_user_id="0USER00000001",
        turn_id="0TURN00000001",
    )
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(answer)
    ) as client:
        runner = _runner({"chat/base": model}, heymoa=AgentApi(client, "token", None))
        async with runner.session(chat_turn, ToolCredentialsDto({})) as session:
            _ = [event async for event in session.stream()]

    message = next(message for message in model.prompts[-1] if isinstance(message, ToolMessage))
    result = ToolResult.from_artifact(message.artifact)
    assert (
        seen[0].url.path,
        dict(seen[0].url.params),
        message.status,
        result is not None and result.failed,
    ) == (
        f"/internal/v2/workspaces/{chat_turn.workspace_id}/query/tasks",
        {"requestedBy": "0USER00000001", "turnId": "0TURN00000001", "projectId": "0PR0JECT00001"},
        "error",
        True,
    )


async def test_업무_직접_읽기가_있어도_복합_질문은_탐색_결과로_돌아온다() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": {"tasks": []}, "error": None})

    model = ScriptedModel(
        replies=[
            AIMessage(
                "",
                tool_calls=[
                    _call(
                        "workspace_explore",
                        {
                            "question": "담당 업무와 미지정 업무를 대조해 줘",
                            "goal": "담당 여부별 업무 대조",
                        },
                        "o1",
                    )
                ],
            ),
            AIMessage("담당 업무와 미지정 업무를 확인했습니다."),
        ]
    )
    explorer = ScriptedModel(
        replies=[
            AIMessage(
                "",
                tool_calls=[
                    _call("workspace_search_tasks", {"assignee": "me"}, "t1"),
                    _call("workspace_search_tasks", {"assignee": "none"}, "t2"),
                ],
            ),
            _report(
                target="workspace", refs=[], fact="담당 여부별 업무를 확인했습니다", exhausted=True
            ),
        ]
    )
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(answer)
    ) as client:
        runner = _runner(
            {"chat/base": model, "explorers/workspace": explorer},
            heymoa=AgentApi(client, "token", None),
        )
        async with runner.session(turn(), ToolCredentialsDto({})) as session:
            _ = [event async for event in session.stream()]

    assert (
        sorted(request.url.params["assignee"] for request in seen),
        any(
            isinstance(message, ToolMessage)
            and "담당 여부별 업무를 확인했습니다" in str(message.content)
            for message in model.prompts[-1]
        ),
    ) == (["me", "none"], True)
