"""이력을 핸드오프 칸 하나로 좁히는 노드.

부수 효과가 없어서 재개 때 다시 돌아도 안전합니다. provider가 이력을 못 보는
격리가 여기서 생깁니다 — 이력 오염과 프리필 3배를 막습니다.
"""

from collections.abc import Mapping
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.agent.chatbot.state import (
    APPROVAL_IDS,
    APPROVALS,
    HANDOFF,
    MESSAGES,
    PROVIDER_MESSAGES,
    STEPS,
    SUMMARY,
    AgentState,
    Handoff,
)
from heymoa.infrastructure.agent.nodes import Node

__all__ = ["build_prep_node"]


def build_prep_node(provider: str, phrases: Mapping[str, str]) -> Node:
    """라우터가 이 갈래를 골랐다는 것은 인자가 이미 `tool.is_valid_call`을 통과했다는 뜻입니다."""

    def prep(state: AgentState) -> dict[str, Any]:
        message = state[MESSAGES][-1]
        if not isinstance(message, AIMessage):
            raise TypeError("handoff 앞 메시지가 AIMessage가 아닙니다")
        call = message.tool_calls[0]
        intent, brief = tool.to_intent_brief(call, phrases)
        handoff: Handoff = {
            "provider": provider,
            "intent": intent,
            "task": brief,
            "tool_call_id": str(call["id"]),
        }
        return {
            HANDOFF: handoff,
            # 핸드오프마다 새로 시작합니다. 비우지 않으면 지난 작업의 도구 결과가
            # 다음 provider 호출에 실려서 모델이 이미 한 일을 또 합니다.
            PROVIDER_MESSAGES: [RemoveMessage(id=REMOVE_ALL_MESSAGES), HumanMessage(brief)],
            APPROVALS: {},
            APPROVAL_IDS: {},
            SUMMARY: "",
            STEPS: 0,
        }

    return prep
