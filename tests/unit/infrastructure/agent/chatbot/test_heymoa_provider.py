"""heymoa provider 로 할 일 하나를 고치는 턴: 연동 없이 보이고, 카드가 server 에서 읽은 바뀌기 전 값을 보이고,
승인 뒤 쓰기가 카드의 승인 id 와 같은 바뀌기 전 값을 싣는가.

배포 정책과 지시문으로 그래프를 세우고 모델만 대본으로 바꿉니다. server 는 대역 transport 입니다.
"""

import json
from typing import Any

import httpx
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    TurnEvent,
    TurnFinished,
)
from heymoa.application.services.chat.turn_context import TurnScopedContexts
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.agent.chatbot.providers.nodes.tools import REJECTED_SHOWN, UNPREPARED
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools import default_catalog
from tests.doubles.chat_models import RoleRegistry, ScriptedModel
from tests.doubles.ports import Sources
from tests.factories.chat import turn
from tests.factories.notes import workspace
from tests.factories.policies import tool_deps

POLICIES = load_policies()
PROJECT = "0PR0JECT00001"
TASK = "0TASK00000001"
TASK_ROW = {
    "taskId": TASK,
    "projectId": PROJECT,
    "projectName": "출시",
    "content": "보고서 초안",
    "due": "2026-10-17",
    "assignee": None,
    "taskStatus": "OPEN",
    "revision": 3,
}


def _call(name: str, args: dict[str, Any], call_id: str) -> dict[str, Any]:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


class _Server:
    """할 일 목록을 읽어 주고 쓰기를 받아 둡니다."""

    def __init__(self, tasks: list[dict[str, Any]]) -> None:
        self.tasks = tasks
        self.writes: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            data: Any = {"tasks": self.tasks, "projects": [{"projectId": PROJECT, "name": "출시"}]}
        else:
            self.writes.append(request)
            data = {"data": {}, "target": {"kind": "TASK", "id": TASK}, "overwritten": []}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _runner(server: _Server) -> LangGraphAgentRunner:
    handoff = _call(
        "handoff_heymoa",
        {"intent": "tasks", "target": "보고서 초안", "task": "기한을 10월 20일로"},
        "o1",
    )
    orchestrator = ScriptedModel(
        replies=[
            AIMessage("기한을 바꿀게요.", tool_calls=[handoff]),
            AIMessage("기한을 바꿨습니다."),
        ]
    )
    update = _call(
        "heymoa_update_task", {"project_id": PROJECT, "task_id": TASK, "due": "2026-10-20"}, "p1"
    )
    provider = ScriptedModel(
        replies=[
            AIMessage("보고서 초안 기한을 고칠게요.", tool_calls=[update]),
            AIMessage("기한을 바꿨습니다."),
        ]
    )
    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(server)),
        "token",
        None,
    )
    return LangGraphAgentRunner(
        POLICIES.chat,
        RoleRegistry({"chat/base": orchestrator, "providers/heymoa": provider}),
        StaticPrompts(POLICIES.prompt_fallbacks),
        default_catalog(POLICIES.chat.limits.rendering),
        tool_deps(heymoa=api),
        TurnScopedContexts(Sources(notes=workspace())),
        InMemorySaver(),
    )


async def _approved(
    server: _Server, decision: ApprovalDecision = ApprovalDecision.APPROVED
) -> list[TurnEvent]:
    runner = _runner(server)
    chat_turn = turn(message="보고서 초안 기한을 10월 20일로 바꿔 줘")
    credentials = ToolCredentialsDto({})
    async with runner.session(chat_turn, credentials) as session:
        events = [event async for event in session.stream()]
    async with runner.session(chat_turn, credentials) as session:
        return events + [event async for event in session.stream(resume=decision)]


def _card(events: list[TurnEvent]) -> ApprovalRequested:
    return next(event for event in events if isinstance(event, ApprovalRequested))


async def test_카드는_server_에서_읽은_바뀌기_전_값과_바뀐_뒤_값을_보인다() -> None:
    events = await _approved(_Server([TASK_ROW]))

    request = _card(events).request
    assert request.summary == "할 일 바꾸기 · 출시 · 보고서 초안"
    assert request.card == {
        "title": "할 일 바꾸기",
        "target": "출시 · 보고서 초안",
        "fields": [{"label": "기한", "before": "2026-10-17", "after": "2026-10-20"}],
    }


async def test_쓰기는_카드의_승인_id_와_카드에_보인_바뀌기_전_값을_싣는다() -> None:
    server = _Server([TASK_ROW])

    events = await _approved(server)

    write = server.writes[0]
    assert (write.url.params["approvalId"], json.loads(write.content)) == (
        _card(events).request.approval_id,
        {"due": {"before": "2026-10-17", "value": "2026-10-20"}},
    )


async def test_대상을_못_읽으면_카드를_내지_않고_쓰지도_않는다() -> None:
    server = _Server([])
    runner = _runner(server)

    async with runner.session(turn(message="기한 바꿔 줘"), ToolCredentialsDto({})) as session:
        events = [event async for event in session.stream()]

    assert (
        [event for event in events if isinstance(event, ApprovalRequested)],
        server.writes,
    ) == ([], [])


def test_못_읽은_쓰기의_안내는_다시_확인하라고_말한다() -> None:
    assert "다시 부릅니다" in UNPREPARED


async def test_거절하면_쓰지_않고_카드_결과는_사용자용_문장이다() -> None:
    """모델에게 쓴 거절 안내가 화면 요약과 대화 이력에 서면 안 됩니다(server 짝 검사 F1)."""
    server = _Server([TASK_ROW])

    events = await _approved(server, ApprovalDecision.REJECTED)

    finished = [event for event in events if isinstance(event, ToolFinished)]
    assert (server.writes, [event.summary for event in finished]) == ([], [REJECTED_SHOWN])


async def test_승인을_건너도_진행_문장은_진행_줄로만_서고_저장되는_답에_없다() -> None:
    """하위 agent 의 진행 문장은 진행 줄로 흐릅니다(APP-1435). 승인 앞뒤 조각의 답 본문과 저장되는 답에는 없습니다."""
    events = await _approved(_Server([TASK_ROW]))

    said = "".join(event.delta for event in events if isinstance(event, TextDelta))
    thought = "".join(event.text for event in events if isinstance(event, ThinkingDelta))
    finished = next(event for event in events if isinstance(event, TurnFinished))
    assert "보고서 초안 기한을 고칠게요.\n" in thought
    assert "고칠게요" not in said
    assert "고칠게요" not in finished.content
    assert finished.content == said
