"""탐색 보고가 「못 찾았고 더 찾을 곳 없음」이면 그 하위 질문이 턴에 남는가. 웹 검색의 문이 읽는 칸입니다."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from heymoa.infrastructure.agent.chatbot.branches.explore import (
    _build_collect_node,
    _build_todo_collect,
)
from heymoa.infrastructure.agent.chatbot.graph_state import HANDOFF, PROVIDER_MESSAGES
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import context

MISSING = "다음 릴리스의 LangGraph 버전"


def _state(missing: list[str], *, exhausted: bool, certainty: str = "confirmed") -> Any:
    finding = {
        "target": "transcript",
        "certainty": certainty,
        "fact": "제출은 11월 17일입니다",
        "refs": [],
        "meeting": "출시 회의",
        "when": "",
        "previous": "",
        "chain": "",
    }
    args = {
        "findings": [finding],
        "headline": "",
        "searched": "전사",
        "missing": missing,
        "exhausted": exhausted,
    }
    call = {"name": "report_findings", "args": args, "id": "r1", "type": "tool_call"}
    report = AIMessage("", tool_calls=[call])
    return {PROVIDER_MESSAGES: [report], HANDOFF: {"tool_call_id": "o1"}}


def _collect_nodes() -> list[Any]:
    return [_build_collect_node("meetings_explore", "회의"), _build_todo_collect("회의")]


@pytest.mark.parametrize("collect", _collect_nodes())
def test_더_찾을_곳이_없다는_보고의_못_찾은_질문이_남는다(collect: Any) -> None:
    turn: AgentContext = context()

    collect(_state([MISSING], exhausted=True), Runtime(context=turn))

    assert turn.unfound == [MISSING]


@pytest.mark.parametrize("collect", _collect_nodes())
def test_더_찾을_곳이_남은_보고는_안_남는다(collect: Any) -> None:
    turn: AgentContext = context()

    collect(_state([MISSING], exhausted=False), Runtime(context=turn))

    assert turn.unfound == []


@pytest.mark.parametrize("certainty", ["confirmed", "partial"])
def test_확인된_발견만_있는_보고는_안_남는다(certainty: str) -> None:
    turn: AgentContext = context()

    _build_collect_node("meetings_explore", "회의")(
        _state([], exhausted=True, certainty=certainty), Runtime(context=turn)
    )

    assert turn.unfound == []
