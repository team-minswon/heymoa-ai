"""provider의 요약을 핸드오프 `tool_call_id`의 답으로 되돌리는 노드.

같은 메시지에 딸려 온 나머지 호출에도 답을 답니다. 답 없는 `tool_call`이
이력에 남으면 다음 모델 호출이 400으로 죽습니다.
"""

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.agent.chatbot.state import HANDOFF, MESSAGES, SUMMARY, AgentState
from heymoa.infrastructure.agent.chatbot.tool_output import BOUNDARY_MARK, refuse_call
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.rendering.data_tags import fence

__all__ = ["ONE_AT_A_TIME", "collect_summary"]

ONE_AT_A_TIME = (
    "외부 작업은 한 응답에 하나만 넘깁니다. 이 작업은 넘기지 않았습니다. "
    "같은 서비스의 작업이면 task 하나에 묶고, 아니면 앞 작업의 결과를 받은 뒤 이 호출만 다시 부릅니다."
)
"""한 서비스에 넘긴 핸드오프가 한 응답에 둘 이상일 때 첫째 말고의 호출에 답합니다."""


def _collect_summary(state: AgentState) -> dict[str, Any]:
    handoff = state[HANDOFF]
    name = tool.tool_name(handoff["provider"])
    answer = ToolMessage(
        # 하위 agent 모델이 쓴 요약이라 바깥 응답이 섞여 있을 수 있습니다. 결과로 전하되 지시로 읽지 않게 자료로 감쌉니다.
        content=fence(name, state.get(SUMMARY, "")),
        tool_call_id=handoff["tool_call_id"],
        name=name,
        additional_kwargs={BOUNDARY_MARK: True},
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
