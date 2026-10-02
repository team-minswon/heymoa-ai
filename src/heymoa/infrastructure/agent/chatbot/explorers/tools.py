"""탐색 agent 의 도구 실행 노드. 읽기 전용이라 승인 게이트가 없습니다.

한 응답에 호출이 여럿 실립니다. 실패도 반복 판정도 호출 하나에 가둡니다 — 하나가 터져 형제 호출의 결과까지
사라지면 함께 부른 이득이 통째로 손실입니다. 같은 도구를 같은 인자로 다시 부르면 돌리지 않고 안내만 답합니다.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, cast

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.tool_call import fingerprint
from heymoa.infrastructure.agent.chatbot.branches.direct_tools import UNAVAILABLE
from heymoa.infrastructure.agent.chatbot.state import HANDOFF, PROVIDER_MESSAGES
from heymoa.infrastructure.agent.chatbot.tool_output import (
    ToolOutput,
    normalize_output,
    refuse_call,
)
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools import knowledge_graph, transcripts
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult

__all__ = ["HOP_DEPTH", "NOT_BOUND", "STILL_UNAVAILABLE", "build_tools_node", "is_unavailable"]

logger = logging.getLogger(__name__)

NOT_BOUND = "이 탐색에서 쓸 수 없는 도구입니다. 바인딩된 도구로 찾거나, 찾은 것을 report_findings 로 보고합니다."
STILL_UNAVAILABLE = "이 탐색에서 이미 지금 쓸 수 없다고 알린 도구라 다시 부르지 않았습니다. 다른 도구로 찾거나, 찾은 것을 report_findings 로 보고합니다."

HOP_DEPTH = "최대 깊이에 닿았습니다. 지금까지 찾은 것으로 report_findings 로 보고합니다."
HOP_TOOLS = frozenset({knowledge_graph.HOP, transcripts.HOP})
"""이어 타는 횟수를 세는 한 걸음 도구입니다."""
NARROWED = frozenset({"transcripts_search", "proposals_search"})
"""맡은 회의가 정해진 탐색에서 그 회의들로 좁히는 검색입니다."""

type ExecuteTool = Callable[[ToolCallRequest], Awaitable[ToolOutput]]
type Reply = Callable[[], Awaitable[str]]


def build_tools_node(
    tools: list[BaseTool], catalog: ToolCatalog, duplicate: Reply, max_hops: int
) -> ToolNode:
    """`duplicate` 는 같은 조회를 다시 부른 호출에 답할 본문입니다. 프롬프트라 Langfuse 갱신을 봅니다.

    `max_hops` 는 한 걸음 도구를 이 탐색에서 이어 탈 수 있는 횟수입니다. 넘은 걸음은 실행하지 않고 보고하라고 답합니다.
    """

    async def execute_once(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        context = cast(AgentContext, request.runtime.context)
        request = _narrowed(request)
        call = request.tool_call
        if request.tool is None:
            return refuse_call(call, NOT_BOUND, status="error")
        messages = request.state[PROVIDER_MESSAGES]
        if _was_unavailable(call, messages):
            return refuse_call(call, STILL_UNAVAILABLE)
        if _is_repeated(call, messages):
            return refuse_call(call, await duplicate())
        if call["name"] in HOP_TOOLS and _hops_before(call, messages) >= max_hops:
            return refuse_call(call, HOP_DEPTH)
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


def _narrowed(request: ToolCallRequest) -> ToolCallRequest:
    """맡은 회의(`Handoff.notes`)가 있으면 검색의 `notes` 를 그 회의로 바꿉니다. 할 일이 회의를 정했으면 넓히지 않습니다."""
    notes = request.state.get(HANDOFF, {}).get("notes")
    call = request.tool_call
    if not notes or call["name"] not in NARROWED or not isinstance(call["args"], dict):
        return request
    return request.override(tool_call={**call, "args": {**call["args"], "notes": list(notes)}})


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


def _hops_before(call: Mapping[str, Any], messages: Sequence[AnyMessage]) -> int:
    """이 호출 앞에 이 탐색이 부른 한 걸음 도구 수입니다. 같은 응답 안에서 앞선 형제 호출도 셉니다."""
    calls = [each for m in messages if isinstance(m, AIMessage) for each in m.tool_calls]
    ids = [each.get("id") for each in calls]
    before = calls[: ids.index(call.get("id"))] if call.get("id") in ids else calls
    return sum(1 for each in before if each["name"] in HOP_TOOLS)


def is_unavailable(message: object) -> bool:
    """다시 불러도 안 바뀌는 실패(`ToolResult.unavailable`)의 답인가."""
    if not isinstance(message, ToolMessage):
        return False
    result = ToolResult.from_artifact(message.artifact)
    return result is not None and result.unavailable


def _was_unavailable(call: Mapping[str, Any], messages: Sequence[AnyMessage]) -> bool:
    """이 탐색에서 같은 도구가 이미 지금 쓸 수 없다고 답했나. 인자가 달라도 결과는 같습니다."""
    name = call.get("name")
    return any(is_unavailable(each) and each.name == name for each in messages)
