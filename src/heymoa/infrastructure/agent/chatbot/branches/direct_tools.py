"""직결 도구 갈래입니다. 검색처럼 답의 일부인 읽기 도구 호출을 하나씩 실행하고 답을 모읍니다."""

import logging
from collections.abc import Awaitable, Callable
from typing import cast

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.domain.value_objects.chat.tool_call import fingerprint
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.tool_output import (
    UNAVAILABLE,
    ExecuteTool,
    ToolOutput,
    build_sequential_tools,
    execute_isolated,
    normalize_output,
    refuse_call,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["NODE", "build_branch"]

logger = logging.getLogger(__name__)

NODE = "direct_tools"

"""바깥이 낸 실패를 이 호출에만 알리는 문구입니다."""

type Reply = Callable[[], Awaitable[str]]
"""실행하지 않은 호출에 답할 본문을 부를 때 받아 옵니다."""


def build_branch(
    tools: list[BaseTool], catalog: ToolCatalog, duplicate: Reply, refused: Reply
) -> Branch:
    """직결 도구 갈래를 만듭니다.

    Args:
        refused: 섞여 들어온, 바인딩하지 않은 호출에 답하는 본문입니다.
    """
    bound = frozenset(each.name for each in tools)

    def claims_call(call: ToolCall) -> bool:
        """바인딩한 이름의 호출만 맡습니다."""
        return call.get("name") in bound

    return Branch(
        name=NODE,
        graph=_build_tool_node(tools, catalog, duplicate, refused),
        claims_call=claims_call,
        answers_leftovers=True,
    )


def _build_tool_node(
    tools: list[BaseTool], catalog: ToolCatalog, duplicate: Reply, refused: Reply
) -> Node:
    bound = frozenset(each.name for each in tools)

    async def execute_once(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        context = cast(AgentContext, request.runtime.context)
        call = request.tool_call
        if request.tool is None:
            if call.get("id") == _first_unbound(request, bound):
                context.metrics.count_refusal()
            return refuse_call(call, await refused(), status="error")
        mark = fingerprint(call.get("name"), call.get("args"))
        if mark in context.executed_tools or _earlier_call(request, mark):
            return refuse_call(call, await duplicate())
        context.executed_tools.add(mark)
        with context.metrics.stage(TOOL):
            output = await execute_isolated(request, execute, "직결")
        if output is None:
            context.executed_tools.discard(mark)
            return refuse_call(call, UNAVAILABLE, status="error")
        result = normalize_output(catalog, output)
        if isinstance(result, ToolMessage) and result.status == "error":
            context.executed_tools.discard(mark)
        return result

    return build_sequential_tools(
        ToolNode(tools, messages_key=MESSAGES, awrap_tool_call=execute_once), MESSAGES
    )


def _earlier_call(request: ToolCallRequest, mark: str) -> bool:
    """같은 응답의 앞선 호출과 같은지 봅니다."""
    for call in request.state[MESSAGES][-1].tool_calls:
        if call["id"] == request.tool_call["id"]:
            return False
        if fingerprint(call.get("name"), call.get("args")) == mark:
            return True
    return False


def _first_unbound(request: ToolCallRequest, bound: frozenset[str]) -> str | None:
    """이 메시지에서 바인딩하지 않은 첫 호출의 id 를 돌려줍니다."""
    calls = request.state[MESSAGES][-1].tool_calls
    return next((each["id"] for each in calls if each["name"] not in bound), None)
