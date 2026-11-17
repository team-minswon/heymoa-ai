"""하위 agent 의 도구 실행 노드입니다. 허용 판정과 실행을 함께 합니다."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection, Mapping
from typing import Any, cast

from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.application.policies.runtime import WRITE_PROTECT_SECONDS
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.infrastructure.agent.chatbot.graph_state import (
    APPROVALS,
    BEFORES,
    HANDOFF,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.providers.guards import Guard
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
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["NOT_ALLOWED", "build_tools_node"]

logger = logging.getLogger(__name__)

NOT_ALLOWED = "현재 작업에서 사용할 수 없는 도구입니다."

REJECTED_SHOWN = "승인하지 않아 실행하지 않았어요"
"""사람이 거절한 쓰기의 화면 요약입니다."""

UNPREPARED = (
    "바뀌기 전 값을 server 에서 읽지 못해 승인 카드를 내지 않았고 보내지 않았습니다. "
    "대상 id 가 맞는지 읽기 도구로 확인하고, 맞으면 다시 부릅니다."
)


def build_tools_node(
    bundles_by_intent: Mapping[str, Collection[str]],
    catalog: ToolCatalog,
    deps: ToolDeps,
    rejection: Callable[[], Awaitable[str]],
    guard: Guard,
    write_protect_seconds: float = WRITE_PROTECT_SECONDS,
) -> Node:
    """하위 agent 의 도구 실행 노드를 만듭니다.

    Args:
        rejection: 거절 `ToolMessage` 의 본문을 주는 쪽입니다.
        write_protect_seconds: 취소가 와도 승인된 쓰기가 끝나기를 기다리는 상한(초)입니다.
    """
    all_bundles = {bundle for bundles in bundles_by_intent.values() for bundle in bundles}

    async def execute_allowed(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        state: ProviderState = request.state
        context = cast(AgentContext, request.runtime.context)
        call = request.tool_call
        allowed = catalog.model_names(
            bundles_by_intent[state[HANDOFF]["intent"]],
            context.credentials.values,
        )
        if call["name"] not in allowed:
            return refuse_call(call, NOT_ALLOWED, status="error")
        if _unprepared(catalog, state, call):
            return refuse_call(call, UNPREPARED, status="error")
        if catalog.is_write(call["name"]) and not _approved(state, call["id"]):
            context.metrics.record_write(str(call["name"]), "rejected")
            return refuse_call(
                call,
                await rejection(),
                shown=deps.phrases.get("code/chat/card/rejected", REJECTED_SHOWN),
            )
        blocked = guard(dict(call), state.get(PROVIDER_MESSAGES, []))
        if blocked is not None:
            return refuse_call(call, blocked, status="error")
        with context.metrics.stage(TOOL):
            if catalog.is_write(call["name"]):
                output = await _execute_protected(request, execute, write_protect_seconds)
            else:
                output = await execute_isolated(request, execute, "provider")
        if output is None:
            return refuse_call(call, UNAVAILABLE, status="error")
        return normalize_output(catalog, output)

    return build_sequential_tools(
        ToolNode(
            catalog.build_all_tools(all_bundles, deps),
            messages_key=PROVIDER_MESSAGES,
            awrap_tool_call=execute_allowed,
        ),
        PROVIDER_MESSAGES,
    )


async def _execute_protected(
    request: ToolCallRequest, execute: ExecuteTool, protect_seconds: float
) -> ToolOutput | None:
    """승인된 쓰기를 취소가 끊지 못하게 실행합니다.

    취소가 오면 쓰기가 끝나기를 `protect_seconds` 까지 기다린 뒤 취소를 그대로 올립니다.
    """
    write = asyncio.ensure_future(execute_isolated(request, execute, "provider"))
    try:
        return await asyncio.shield(write)
    except asyncio.CancelledError:
        tool = request.tool_call.get("name")
        if not write.done():
            await asyncio.wait({write}, timeout=protect_seconds)
        if write.done():
            logger.warning("취소가 왔지만 승인된 쓰기를 마치고 끊었습니다: tool=%s", tool)
        else:
            logger.warning(
                "보호 시간 안에 승인된 쓰기가 끝나지 않아 끊습니다. 실행 여부를 알 수 없습니다: tool=%s",
                tool,
            )
        raise


def _unprepared(catalog: ToolCatalog, state: ProviderState, call: Mapping[str, Any]) -> bool:
    """카드 전에 읽어야 하는데 못 읽은 쓰기인지 봅니다."""
    if catalog.prepare_of(str(call["name"])) is None:
        return False
    return (state.get(BEFORES) or {}).get(str(call["id"])) is None


def _approved(state: ProviderState, call_id: object) -> bool:
    """승인된 결정인지 봅니다."""
    decision = state.get(APPROVALS, {}).get(str(call_id))
    return decision == ApprovalDecision.APPROVED
