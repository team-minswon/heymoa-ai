"""하위 agent의 도구 실행 노드.

허용 판정과 실행이 한 자리에 있습니다. 갈라 두면 바인딩에 없던 이름이 실행에
닿는 길이 생기고, 그게 승인 게이트 우회입니다.

보는 것이 넷입니다. 이 intent에 그 도구가 있나, 연동이 됐나, 쓰기면 승인을 받았나,
그리고 provider 자기 규칙(`guard`)을 지켰나.
"""

from collections.abc import Awaitable, Callable, Collection, Mapping
from typing import cast

from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.agent.chatbot.providers.guards import Guard
from heymoa.infrastructure.agent.chatbot.state import (
    APPROVALS,
    HANDOFF,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.tool_output import (
    UNAVAILABLE,
    ExecuteTool,
    ToolOutput,
    execute_isolated,
    normalize_output,
    refuse_call,
)
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps

__all__ = ["NOT_ALLOWED", "build_tools_node"]

NOT_ALLOWED = "현재 작업에서 사용할 수 없는 도구입니다."


def build_tools_node(
    bundles_by_intent: Mapping[str, Collection[str]],
    catalog: ToolCatalog,
    deps: ToolDeps,
    rejection: Callable[[], Awaitable[str]],
    guard: Guard,
) -> ToolNode:
    """`rejection`은 거절 `ToolMessage`의 본문을 주는 쪽입니다.

    문구를 코드에 박으면 모델이 거절을 무시하고 같은 호출을 다시 시도할 때 고칠
    자리가 배포뿐입니다. 프롬프트로 두면 Langfuse에서 고칩니다.
    """
    all_bundles = {bundle for bundles in bundles_by_intent.values() for bundle in bundles}

    async def execute_allowed(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        state: ProviderState = request.state
        # 이 턴의 컨텍스트입니다. 세션이 넣은 것을 그대로 씁니다.
        context = cast(AgentContext, request.runtime.context)
        call = request.tool_call
        allowed = catalog.model_names(
            bundles_by_intent[state[HANDOFF]["intent"]],
            context.credentials.values,
        )
        if call["name"] not in allowed:
            return refuse_call(call, NOT_ALLOWED, status="error")
        if catalog.is_write(call["name"]) and not _approved(state, call["id"]):
            return refuse_call(call, await rejection())
        blocked = guard(dict(call), state.get(PROVIDER_MESSAGES, []))
        if blocked is not None:
            return refuse_call(call, blocked, status="error")
        # 실행만 잽니다. 거절로 끝난 호출을 도구 시간으로 세면 안 됩니다.
        with context.metrics.stage(TOOL):
            output = await execute_isolated(request, execute, "provider")
        if output is None:
            return refuse_call(call, UNAVAILABLE, status="error")
        return normalize_output(catalog, output)

    return ToolNode(
        catalog.build_all_tools(all_bundles, deps),
        messages_key=PROVIDER_MESSAGES,
        awrap_tool_call=execute_allowed,
    )


def _approved(state: ProviderState, call_id: object) -> bool:
    """`==`으로 봅니다. checkpoint 역직렬화가 StrEnum을 순수 `str`로 돌려주면
    `is`는 승인을 조용히 거절로 뒤집습니다."""
    decision = state.get(APPROVALS, {}).get(str(call_id))
    return decision == ApprovalDecision.APPROVED
