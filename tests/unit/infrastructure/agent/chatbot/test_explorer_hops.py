"""탐색 하나가 한 걸음 도구를 이어 타는 횟수에 상한이 걸리나. 넘은 걸음은 실행하지 않고 보고하라고 답합니다."""

from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.services.chat.turn_context import TurnScopedContexts
from heymoa.infrastructure.agent.chatbot.explorers.tools import HOP_DEPTH
from heymoa.infrastructure.agent.chatbot.runner import LangGraphAgentRunner
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools import default_catalog
from tests.doubles.chat_models import RoleRegistry, ScriptedModel
from tests.doubles.ports import Sources
from tests.factories.notes import brief, snapshot, workspace
from tests.factories.policies import tool_deps
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    POLICIES,
    _call,
    _orchestrator,
    _report,
    _runner,
    _turn,
)
from tests.unit.infrastructure.tools.test_graph_query_reads import ITEM, _page
from tests.unit.infrastructure.tools.test_heymoa_reads import NOTE, PROJECT


def _hop(minute: int) -> AIMessage:
    args = {"note": "N1", "at": f"{minute:02d}:00", "looking_for": "제출일"}
    return AIMessage("", tool_calls=[_call("transcript_hop", args, f"h{minute}")])


def _limited(depth: int) -> Any:
    explorers = dict(POLICIES.chat.explorers)
    explorers["meetings"] = explorers["meetings"].model_copy(update={"max_hop_depth": depth})
    return replace(POLICIES, chat=POLICIES.chat.model_copy(update={"explorers": explorers}))


async def test_최대_깊이를_넘은_걸음은_실행하지_않고_보고하라고_답한다() -> None:
    explorer = ScriptedModel(replies=[_hop(1), _hop(2), _hop(3), _report(call_id="r1")])
    await _turn(
        _runner({"chat/base": _orchestrator(), "explorers/meetings": explorer}, _limited(2))
    )

    answers = [m for m in explorer.prompts[3] if isinstance(m, ToolMessage)]
    assert [HOP_DEPTH in str(each.content) for each in answers] == [False, False, True]


def _graph_runner(
    models: dict[str, ScriptedModel], policies: Any, api: AgentApi
) -> LangGraphAgentRunner:
    sources = Sources(note=snapshot(NOTE), notes=workspace(brief(NOTE, project_id=PROJECT)))
    return LangGraphAgentRunner(
        policies.chat,
        RoleRegistry(models),
        StaticPrompts(policies.prompt_fallbacks),
        default_catalog(policies.chat.limits.rendering),
        tool_deps(heymoa=api),
        TurnScopedContexts(sources),
        InMemorySaver(),
    )


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_그래프_페이지_일곱개를_이어읽어도_전사_깊이_상한으로_차단하지_않는다(
    domain: str,
) -> None:
    approved = domain == "knowledge"
    role = "knowledge" if approved else "meetings"
    graph_name = f"workspace_{domain}_relations"
    replies = []
    for index in range(7):
        args = {
            "project" if approved else "note": PROJECT if approved else "N1",
            "items" if approved else "proposals": [ITEM],
            "hops": 1,
            "stop_on_target": False,
        }
        if approved:
            args["approval_version"] = 4
        if index:
            args["after_relation_id" if approved else "after_sequence"] = (
                f"{index:013d}" if approved else index
            )
        replies.append(AIMessage("", tool_calls=[_call(graph_name, args, f"g{index}")]))
    explorer = ScriptedModel(replies=[*replies, _report(target=domain, refs=[], exhausted=True)])
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        index = len(seen)
        page = _page(domain) | {"reachedDepth": 1, "relationQueries": 1}
        page["relations"][0]["hop"] = 1
        page["continuations"] = (
            []
            if index == 7
            else [
                {
                    "itemIds" if approved else "proposalIds": [ITEM],
                    "afterRelationId" if approved else "afterSequence": f"{index:013d}"
                    if approved
                    else index,
                    "remainingHops": 1,
                    "hopOffset": 0,
                }
            ]
        )
        page.update(truncated=index < 7, stopReason="LIMIT" if index < 7 else "EXHAUSTED")
        return httpx.Response(200, json={"success": True, "data": page, "error": None})

    explorers = dict(POLICIES.chat.explorers)
    # 페이지 수가 전사 깊이 상한과 무관함을 확인합니다.
    explorers[role] = explorers[role].model_copy(update={"max_hop_depth": 2})
    policies = replace(POLICIES, chat=POLICIES.chat.model_copy(update={"explorers": explorers}))
    handoff = _call(
        f"{role}_explore", {"question": "관계 확인", "goal": "남은 관계 페이지 확인"}, "o1"
    )
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        await _turn(
            _graph_runner(
                {"chat/base": _orchestrator(handoff), f"explorers/{role}": explorer},
                policies,
                AgentApi(client, "token", None),
            ),
            project_ids=(PROJECT,) if approved else (),
            note_ids=(NOTE,),
        )

    position = "afterRelationId" if approved else "afterSequence"
    assert (
        [request.url.params.get(position) for request in seen],
        any(
            HOP_DEPTH in str(message.content)
            for message in explorer.prompts[-1]
            if isinstance(message, ToolMessage)
        ),
    ) == ([None, *[f"{index:013d}" if approved else str(index) for index in range(1, 7)]], False)
