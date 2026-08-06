"""직결 도구 갈래. 검색처럼 답의 일부인 읽기 도구가 여기로 옵니다.

서브그래프를 거치지 않습니다. 가장 흔한 도구 턴에 모델 호출 두 번을 더 물기 때문입니다.
**대신 승인 게이트가 없습니다** — 쓰기가 섞이면 승인 없이 실행됩니다.
`builder`의 기동 검증이 그것을 막습니다.

같은 조회를 이 턴에 이미 했으면 도구를 다시 돌리지 않고 안내만 답합니다. 라우팅에서
막지 않는 이유는 답 없는 `tool_call`이 남으면 다음 모델 호출이 400으로 죽기 때문입니다.
"""

from collections.abc import Awaitable, Callable
from typing import cast

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.domain.value_objects.tool_call import fingerprint
from heymoa.infrastructure.agent.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.state import MESSAGES
from heymoa.infrastructure.agent.tool_output import ToolOutput, normalize, refuse
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["NODE", "branch"]

NODE = "direct_tools"

type ExecuteTool = Callable[[ToolCallRequest], Awaitable[ToolOutput]]
type Duplicate = Callable[[], Awaitable[str]]


def branch(tools: list[BaseTool], catalog: ToolCatalog, duplicate: Duplicate) -> Branch:
    bound = frozenset(each.name for each in tools)

    def claims(call: ToolCall) -> bool:
        """바인딩한 이름만 맡습니다. 모델이 지어낸 이름은 거절 갈래로 갑니다."""
        return call.get("name") in bound

    return Branch(name=NODE, graph=_node(tools, catalog, duplicate), claims=claims)


def _node(tools: list[BaseTool], catalog: ToolCatalog, duplicate: Duplicate) -> ToolNode:
    async def wrap(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        context = cast(AgentContext, request.runtime.context)
        mark = fingerprint(request.tool_call.get("name"), request.tool_call.get("args"))
        if mark in context.executed_tools:
            return refuse(request.tool_call, await duplicate())
        with context.metrics.stage(TOOL):
            output = await execute(request)
        result = normalize(catalog, output)
        # 실패한 것은 반복이 아니라 재시도입니다. 성공한 조회만 기억합니다.
        if isinstance(result, ToolMessage) and result.status != "error":
            context.executed_tools.add(mark)
        return result

    return ToolNode(tools, messages_key=MESSAGES, awrap_tool_call=wrap)
