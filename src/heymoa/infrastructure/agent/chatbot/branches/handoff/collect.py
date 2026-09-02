"""provider의 요약을 핸드오프 `tool_call_id`의 답으로 되돌리는 노드.

같은 메시지에 딸려 온 **나머지 호출에도 답을 답니다.** 답 없는 `tool_call`이
이력에 남으면 다음 모델 호출이 400으로 죽습니다.
"""

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.agent.chatbot.state import HANDOFF, MESSAGES, SUMMARY, AgentState
from heymoa.infrastructure.agent.chatbot.tool_output import refuse_call
from heymoa.infrastructure.agent.nodes import Node

__all__ = ["ONE_AT_A_TIME", "collect_summary"]

ONE_AT_A_TIME = "핸드오프와 다른 도구를 같이 부를 수 없습니다. 하나씩 불러 주세요."


def _collect_summary(state: AgentState) -> dict[str, Any]:
    handoff = state[HANDOFF]
    answer = ToolMessage(
        content=state.get(SUMMARY, ""),
        tool_call_id=handoff["tool_call_id"],
        name=tool.tool_name(handoff["provider"]),
    )
    return {MESSAGES: [answer, *_refuse_leftovers(state, handoff["tool_call_id"])]}


def _refuse_leftovers(state: AgentState, answered: str) -> list[ToolMessage]:
    message = state[MESSAGES][-1]
    if not isinstance(message, AIMessage):
        return []
    return [
        refuse_call(call, ONE_AT_A_TIME, status="error")
        for call in message.tool_calls
        if str(call["id"]) != answered
    ]


collect_summary: Node = _collect_summary
"""provider의 요약을 핸드오프 호출의 답으로 되돌립니다."""
