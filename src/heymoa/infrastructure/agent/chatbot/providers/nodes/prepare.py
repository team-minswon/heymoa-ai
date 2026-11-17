"""승인 노드 앞에서 고치는 쓰기의 바뀌기 전 값을 읽어 state 에 남깁니다.

승인 노드는 재개 때 처음부터 다시 돌아서 거기서 읽으면 카드와 실행이 다른 값을 봅니다. 이 노드는
interrupt 가 없어 한 번만 돌고, 승인 카드와 쓰기 도구가 같은 값(`provider_befores`)을 읽습니다.
"""

from typing import Any

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from heymoa.infrastructure.agent.chatbot.state import (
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
