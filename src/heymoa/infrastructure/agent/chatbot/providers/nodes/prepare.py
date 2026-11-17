"""승인 노드 앞에서 고치는 쓰기의 바뀌기 전 값을 읽어 state 에 남깁니다."""

from typing import Any

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from heymoa.infrastructure.agent.chatbot.graph_state import (
    BEFORES,
    NAMES,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["build_prepare_node"]


def build_prepare_node(catalog: ToolCatalog, deps: ToolDeps) -> Node:
    async def prepare(state: ProviderState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        last = state[PROVIDER_MESSAGES][-1]
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        befores: dict[str, Any] = {}
        names: dict[str, dict[str, str]] = {}
        for call in calls:
            if not isinstance(call["args"], dict):
                continue
            call_id = str(call["id"])
            reader = catalog.prepare_of(call["name"])
            if reader is not None:
                befores[call_id] = await reader(call["args"], deps, runtime.context)
            namer = catalog.names_of(call["name"])
            if namer is not None:
                before = befores.get(call_id)
                names[call_id] = await namer(call["args"], before, deps, runtime.context)
        return {BEFORES: befores, NAMES: names}

    return prepare
