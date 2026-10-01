"""탐색 agent 의 도구 실행 노드. 읽기 전용이라 승인 게이트가 없습니다.

한 응답에 호출이 여럿 실립니다. 실패도 반복 판정도 호출 하나에 가둡니다 — 하나가 터져 형제 호출의 결과까지
사라지면 함께 부른 이득이 통째로 손실입니다. 같은 도구를 같은 인자로 다시 부르면 돌리지 않고 안내만 답합니다.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, cast

from langchain_core.messages import AIMessage, AnyMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.tool_call import fingerprint
from heymoa.infrastructure.agent.chatbot.branches.direct_tools import UNAVAILABLE
from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.tool_output import (
    ToolOutput,
    normalize_output,
    refuse_call,
)
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["NOT_BOUND", "build_tools_node"]

logger = logging.getLogger(__name__)

NOT_BOUND = "이 탐색에서 쓸 수 없는 도구입니다. 바인딩된 도구로 찾거나, 찾은 것을 report_findings 로 보고합니다."

type ExecuteTool = Callable[[ToolCallRequest], Awaitable[ToolOutput]]
type Reply = Callable[[], Awaitable[str]]


def build_tools_node(tools: list[BaseTool], catalog: ToolCatalog, duplicate: Reply) -> ToolNode:
    """`duplicate` 는 같은 조회를 다시 부른 호출에 답할 본문입니다. 프롬프트라 Langfuse 갱신을 봅니다."""

    async def execute_once(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        context = cast(AgentContext, request.runtime.context)
        call = request.tool_call
        if request.tool is None:
            return refuse_call(call, NOT_BOUND, status="error")
        if _is_repeated(call, request.state[PROVIDER_MESSAGES]):
            return refuse_call(call, await duplicate())
        with context.metrics.stage(TOOL):
            try:
                output = await execute(request)
            except DomainError as exc:
                logger.warning(
                    "탐색 도구가 실패했습니다: tool=%s error_type=%s %s",
                    call.get("name"),
                    type(exc).__name__,
                    failure_where(exc),
                )
                return refuse_call(call, UNAVAILABLE, status="error")
        return normalize_output(catalog, output)

    return ToolNode(tools, messages_key=PROVIDER_MESSAGES, awrap_tool_call=execute_once)


def _is_repeated(call: Mapping[str, Any], messages: Sequence[AnyMessage]) -> bool:
    """이 응답 앞의 응답들이 같은 도구를 같은 인자로 이미 불렀나. 이 응답 안의 형제 호출은 안 봅니다."""
    mark = fingerprint(call.get("name"), call.get("args"))
    earlier = [
        each
        for message in messages[:-1]
        if isinstance(message, AIMessage)
        for each in message.tool_calls
    ]
    return any(fingerprint(each.get("name"), each.get("args")) == mark for each in earlier)
