"""아무 갈래도 맡지 않은 호출에 답하는 갈래입니다."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES, AgentState
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.tool_output import refuse_call
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["NODE", "TOOL_LIST", "Body", "build_branch", "refusal_body"]

NODE = "refusal"

TOOL_LIST = "부를 수 있는 도구: "
"""부를 수 있는 도구 목록 앞에 붙이는 머리말입니다."""

type Body = Callable[[], Awaitable[str]]
"""거절 `ToolMessage` 의 본문을 부를 때 받아 옵니다."""


def refusal_body(instruction: Body, known: Sequence[str]) -> Body:
    """프롬프트 본문 뒤에 부를 수 있는 도구 목록을 붙여 거절 본문을 만듭니다."""
    names = ", ".join(known) or "없습니다"

    async def body() -> str:
        return f"{(await instruction()).rstrip()}\n{TOOL_LIST}{names}"

    return body


def build_branch(body: Body) -> Branch:
    """남은 호출을 받는 갈래를 만듭니다."""
    return Branch(name=NODE, graph=_build_refusal_node(body), claims_call=_claims_nothing)


def _claims_nothing(call: ToolCall) -> bool:
    return False


def _build_refusal_node(body: Body) -> Node:
    async def refusal(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        message = state[MESSAGES][-1]
        if not isinstance(message, AIMessage) or not message.tool_calls:
            return {}
        runtime.context.metrics.count_refusal()
        content = await body()
        return {
            MESSAGES: [refuse_call(call, content, status="error") for call in message.tool_calls]
        }

    return refusal
