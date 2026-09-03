"""하위 agent가 언제 멈추나.

설계는 탈출을 넷으로 정했습니다(`agent-design.md`). 그중 둘이 코드 판정이고 여기가
그 판정입니다. 없으면 provider가 같은 도구를 한도까지 반복하고, 그 사실이 중단
문구에만 남습니다.
"""

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.providers import exits


def _call(name: str, args: dict[str, object], call_id: str = "c1") -> dict[str, object]:
    return {"name": name, "args": args, "id": call_id}


def test_같은_도구를_같은_인자로_다시_부르면_헛돎이다() -> None:
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[_call("linear_search_issues", {"term": "결제"}, "c1")]),
        ToolMessage("없습니다", tool_call_id="c1", name="linear_search_issues"),
        AIMessage("", tool_calls=[_call("linear_search_issues", {"term": "결제"}, "c2")]),
    ]
    assert exits.is_repeating(messages)


def test_인자가_다르면_헛돎이_아니다() -> None:
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[_call("linear_search_issues", {"term": "결제"}, "c1")]),
        ToolMessage("없습니다", tool_call_id="c1", name="linear_search_issues"),
        AIMessage("", tool_calls=[_call("linear_search_issues", {"term": "환불"}, "c2")]),
    ]
    assert not exits.is_repeating(messages)


def test_키_순서가_달라도_같은_인자로_본다() -> None:
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[_call("t", {"a": 1, "b": 2}, "c1")]),
        AIMessage("", tool_calls=[_call("t", {"b": 2, "a": 1}, "c2")]),
    ]
    assert exits.is_repeating(messages)


def test_실패가_이어지면_센다() -> None:
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[_call("t", {}, "c1")]),
        ToolMessage("실패", tool_call_id="c1", name="t", status="error"),
        AIMessage("", tool_calls=[_call("t", {"x": 1}, "c2")]),
        ToolMessage("실패", tool_call_id="c2", name="t", status="error"),
    ]
    assert exits.consecutive_failures(messages) == 2


def test_중간에_성공이_있으면_실패_연속이_끊긴다() -> None:
    messages: list[AnyMessage] = [
        ToolMessage("실패", tool_call_id="c1", name="t", status="error"),
        ToolMessage("성공", tool_call_id="c2", name="t"),
        ToolMessage("실패", tool_call_id="c3", name="t", status="error"),
    ]
    assert exits.consecutive_failures(messages) == 1


def test_거절은_실패로_세지_않는다() -> None:
    """거절은 `status="success"`입니다. 여기서 세면 사용자가 막은 작업을 provider가
    설명할 기회 없이 끊깁니다."""
    messages: list[AnyMessage] = [ToolMessage("사용자가 거절했습니다", tool_call_id="c1", name="t")]
    assert exits.consecutive_failures(messages) == 0


def test_중단_사유는_헛돎이_먼저다() -> None:
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[_call("t", {}, "c1")]),
        ToolMessage("실패", tool_call_id="c1", name="t", status="error"),
        AIMessage("", tool_calls=[_call("t", {}, "c2")]),
    ]
    assert exits.stop_reason(messages, max_failures=1) == exits.REPEATED


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ([ToolMessage("실패", tool_call_id="c1", name="t", status="error")], exits.FAILED),
        ([HumanMessage("작업")], exits.OVER_STEPS),
    ],
)
def test_헛돎이_아니면_실패_다음이_단계_한도다(messages: list[AnyMessage], expected: str) -> None:
    assert exits.stop_reason(messages, max_failures=1) == expected


def test_중단할_때_이미_실행된_것을_같이_올린다() -> None:
    """사유만 올리면 이슈를 만든 뒤 중단한 턴이 "아무 일도 없었다"로 보입니다."""
    messages: list[AnyMessage] = [
        AIMessage("", tool_calls=[_call("linear_create_issue", {}, "c1")]),
        ToolMessage("APP-1 이슈를 만들었습니다", tool_call_id="c1", name="linear_create_issue"),
    ]
    assert "APP-1 이슈를 만들었습니다" in exits.executed_note(messages)


def test_실행된_것이_없으면_빈_문자열이다() -> None:
    messages: list[AnyMessage] = [AIMessage("", tool_calls=[_call("t", {}, "c1")])]
    assert exits.executed_note(messages) == ""
