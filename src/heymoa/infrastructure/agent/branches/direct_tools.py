"""직결 도구 갈래. 검색처럼 답의 일부인 읽기 도구가 여기로 옵니다.

서브그래프를 거치지 않습니다. 가장 흔한 도구 턴에 모델 호출 두 번을 더 물기 때문입니다.
**대신 승인 게이트가 없습니다** — 쓰기가 섞이면 승인 없이 실행됩니다.
`builder`의 기동 검증이 그것을 막습니다.
"""

from collections.abc import Awaitable, Callable
from typing import cast

from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.infrastructure.agent.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.state import MESSAGES
from heymoa.infrastructure.agent.tool_output import ToolOutput, normalize
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["NODE", "branch"]

NODE = "direct_tools"

type ExecuteTool = Callable[[ToolCallRequest], Awaitable[ToolOutput]]


def branch(tools: list[BaseTool], catalog: ToolCatalog) -> Branch:
    bound = frozenset(each.name for each in tools)

    def claims(call: ToolCall) -> bool:
        """바인딩한 이름만 맡습니다. 모델이 지어낸 이름은 거절 갈래로 갑니다."""
        return call.get("name") in bound

    return Branch(name=NODE, graph=_node(tools, catalog), claims=claims)


def _node(tools: list[BaseTool], catalog: ToolCatalog) -> ToolNode:
    async def wrap(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        context = cast(AgentContext, request.runtime.context)
        with context.metrics.stage(TOOL):
            output = await execute(request)
        return normalize(catalog, output)

    return ToolNode(tools, messages_key=MESSAGES, awrap_tool_call=wrap)
