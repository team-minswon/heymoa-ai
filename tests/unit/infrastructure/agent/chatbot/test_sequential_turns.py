"""실제 채팅 갈래의 순차 실행과 턴 사이 독립성을 확인합니다."""

from dataclasses import replace
from typing import Any

import anyio
import httpx
import pytest
from langchain_core.messages import AIMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import ToolFinished
from heymoa.infrastructure.server.agent_api import AgentApi
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import POLICIES, _call, _report, _runner


def _empty_page() -> httpx.Response:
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


@pytest.mark.parametrize("lane", ["direct", "explorer", "provider"])
async def test_각_갈래가_첫_실패를_마친_뒤_다음_호출을_실행한다(lane: str) -> None:
    called: list[str] = []
    read = AIMessage(
        "",
        tool_calls=[
            _call("workspace_search_tasks", {"assignee": "me"}, "r1"),
            _call("workspace_search_tasks", {"assignee": "none"}, "r2"),
        ],
    )
    done = AIMessage("일부만 확인했습니다.")
    models = {"chat/base": ScriptedModel(replies=[read, done])}
    if lane == "explorer":
        handoff = _call(
            "workspace_explore", {"question": "업무 대조", "goal": "담당 여부 대조"}, "o1"
        )
        models["chat/base"] = ScriptedModel(replies=[AIMessage("", tool_calls=[handoff]), done])
        models["explorers/workspace"] = ScriptedModel(
            replies=[read, _report(target="workspace", refs=[], exhausted=True)]
        )
    if lane == "provider":
        handoff = _call("handoff_heymoa", {"intent": "tasks", "task": "업무 대조"}, "o1")
        models["chat/base"] = ScriptedModel(replies=[AIMessage("", tool_calls=[handoff]), done])
        models["providers/heymoa"] = ScriptedModel(replies=[read, done])

    async def respond(request: httpx.Request) -> httpx.Response:
        assignee = request.url.params["assignee"]
        called.append(f"start-{assignee}")
        await anyio.lowlevel.checkpoint()
        called.append(f"end-{assignee}")
        return (
            httpx.Response(503, text="down")
            if request.url.params["assignee"] == "me"
            else _empty_page()
        )

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        # 읽기 상한이 순차 노드의 결함을 가리지 않게 두 호출을 허용합니다.
        policies = replace(
            POLICIES,
            chat=POLICIES.chat.model_copy(
                update={
                    "limits": POLICIES.chat.limits.model_copy(update={"max_concurrent_reads": 2})
                }
            ),
        )
        runner = _runner(models, policies, heymoa=AgentApi(client, "token", None))
        async with runner.session(turn(), ToolCredentialsDto({})) as session:
            events = [event async for event in session.stream()]

    assert (
        called,
        [
            (event.tool_call_id, event.status)
            for event in events
            if isinstance(event, ToolFinished) and event.tool_call_id in {"r1", "r2"}
        ],
    ) == (["start-me", "end-me", "start-none", "end-none"], [("r1", "error"), ("r2", "success")])


async def test_다른_턴은_앞_턴의_읽기가_끝나기_전에도_진행한다() -> None:
    entered: list[str] = []
    finished: list[str] = []
    both = anyio.Event()
    read = AIMessage("", tool_calls=[_call("workspace_search_tasks", {"assignee": "me"}, "r1")])
    model = ScriptedModel(replies=[read, read, AIMessage("확인했습니다.")])

    async def respond(request: httpx.Request) -> httpx.Response:
        entered.append(request.url.params["turnId"])
        if len(entered) == 2:
            both.set()
        await both.wait()
        return _empty_page()

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        runner = _runner({"chat/base": model}, heymoa=AgentApi(client, "token", None))

        async def consume(identity: str) -> None:
            chat_turn = replace(turn(chat_id=identity), turn_id=identity)
            async with runner.session(chat_turn, ToolCredentialsDto({})) as session:
                _ = [event async for event in session.stream()]
            finished.append(identity)

        with anyio.fail_after(5):
            async with anyio.create_task_group() as group:
                group.start_soon(consume, "0TURN00000001")
                group.start_soon(consume, "0TURN00000002")

    assert (sorted(entered), sorted(finished)) == (
        ["0TURN00000001", "0TURN00000002"],
        ["0TURN00000001", "0TURN00000002"],
    )


async def test_한_턴의_다음_위임은_앞_위임의_읽기_후에_시작한다() -> None:
    observed: list[str] = []

    class MeetingModel(ScriptedModel):
        def _stream(self, *args: Any, **kwargs: Any) -> Any:
            observed.append("meeting-model")
            yield from super()._stream(*args, **kwargs)

    root = ScriptedModel(
        replies=[
            AIMessage(
                "",
                tool_calls=[
                    _call(
                        "workspace_explore", {"question": "담당 업무", "goal": "담당 업무"}, "o1"
                    ),
                    _call("meetings_explore", {"question": "회의 결론", "goal": "회의 결론"}, "o2"),
                ],
            ),
            AIMessage("확인했습니다."),
        ]
    )
    workspace = ScriptedModel(
        replies=[
            AIMessage("", tool_calls=[_call("workspace_search_tasks", {"assignee": "me"}, "r1")]),
            _report(target="workspace", refs=[], exhausted=True),
        ]
    )

    async def respond(_request: httpx.Request) -> httpx.Response:
        observed.append("workspace-read")
        await anyio.lowlevel.checkpoint()
        observed.append("workspace-end")
        return _empty_page()

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        runner = _runner(
            {
                "chat/base": root,
                "explorers/workspace": workspace,
                "explorers/meetings": MeetingModel(replies=[_report()]),
            },
            heymoa=AgentApi(client, "token", None),
        )
        async with runner.session(turn(), ToolCredentialsDto({})) as session:
            _ = [event async for event in session.stream()]

    assert observed == ["workspace-read", "workspace-end", "meeting-model"]
