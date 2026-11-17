"""아무 갈래도 맡지 않은 호출에 답하는 갈래.

맡을 갈래가 없는 것과 답을 안 하는 것은 다릅니다. 답 없는 `tool_call`이 이력에
남으면 다음 모델 호출이 400으로 죽습니다. 여기가 마지막 그물입니다.

여기로 오는 경우는 셋입니다. 모델이 지어낸 이름, 인자가 틀린 핸드오프, 읽기 없이
서로 다른 갈래의 호출을 한 메시지에 섞은 것입니다. 읽기가 섞였으면 직결 도구 갈래가
받아서 같은 본문으로 답합니다.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, AgentState
from heymoa.infrastructure.agent.chatbot.tool_output import refuse_call
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["NODE", "TOOL_LIST", "Body", "build_branch", "refusal_body"]

NODE = "refusal"

TOOL_LIST = "부를 수 있는 도구: "
"""목록을 같이 줍니다. 이름이 틀렸다고만 알리면 모델이 다음 턴에 또 지어냅니다.
레거시 `ToolNode`가 하던 일이라 갈래로 옮기면서 같이 옮겼습니다."""

type Body = Callable[[], Awaitable[str]]
"""거절 `ToolMessage` 의 본문을 부를 때 받아 옵니다."""


def refusal_body(instruction: Body, known: Sequence[str]) -> Body:
    """프롬프트 본문 뒤에 부를 수 있는 도구 목록을 코드가 붙입니다. 직결 도구 갈래도 같은 본문을 씁니다.

    본문을 `format` 하지 않습니다. 프롬프트에 중괄호가 들어오면 변수로 읽혀 턴이 죽습니다.
    """
    names = ", ".join(known) or "없습니다"

    async def body() -> str:
        return f"{(await instruction()).rstrip()}\n{TOOL_LIST}{names}"

    return body


def build_branch(body: Body) -> Branch:
    """아무것도 맡지 않습니다. 라우터가 남은 것을 여기로 보냅니다."""
    return Branch(name=NODE, graph=_build_refusal_node(body), claims_call=_claims_nothing)


def _claims_nothing(call: ToolCall) -> bool:
    return False


def _build_refusal_node(body: Body) -> Node:
    async def refusal(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        message = state[MESSAGES][-1]
        if not isinstance(message, AIMessage) or not message.tool_calls:
            return {}
        # 여기로 온 왕복 하나는 답을 못 낸 왕복입니다. 늘어나면 병렬 호출을 되돌립니다.
        runtime.context.metrics.count_refusal()
        content = await body()
        return {
            MESSAGES: [refuse_call(call, content, status="error") for call in message.tool_calls]
        }

    return refusal
