"""이력을 핸드오프 칸 하나로 좁히는 노드입니다."""

from collections.abc import Mapping
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.agent.chatbot.graph_state import (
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
    """핸드오프 칸 하나로 이력을 좁히는 노드를 만듭니다."""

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
            PROVIDER_MESSAGES: [RemoveMessage(id=REMOVE_ALL_MESSAGES), HumanMessage(brief)],
            APPROVALS: {},
            APPROVAL_IDS: {},
            SUMMARY: "",
            STEPS: 0,
        }

    return prep
