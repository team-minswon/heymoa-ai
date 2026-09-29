"""직결 도구 갈래. 검색처럼 답의 일부인 읽기 도구가 여기로 옵니다.

서브그래프를 거치지 않습니다. 가장 흔한 도구 턴에 모델 호출 두 번을 더 물기 때문입니다.
대신 승인 게이트가 없습니다 — 쓰기가 섞이면 승인 없이 실행됩니다.
`builder`의 기동 검증이 그것을 막습니다.

같은 조회를 이 턴에 이미 했으면 도구를 다시 돌리지 않고 안내만 답합니다. 라우팅에서
막지 않는 이유는 답 없는 `tool_call`이 남으면 다음 모델 호출이 400으로 죽기 때문입니다.

한 메시지에 호출이 여럿 실립니다. 실패도 반복 판정도 호출 하나에 가둡니다. 하나가
터져서 형제 호출의 결과까지 사라지면 병렬로 묶은 이득이 통째로 손실이 됩니다.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import cast

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest

from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.tool_call import fingerprint
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.state import MESSAGES
from heymoa.infrastructure.agent.chatbot.tool_output import (
    ToolOutput,
    normalize_output,
    refuse_call,
)
from heymoa.infrastructure.observability import TOOL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["NODE", "UNAVAILABLE", "build_branch"]

logger = logging.getLogger(__name__)

NODE = "direct_tools"

UNAVAILABLE = "그 도구를 지금 쓸 수 없습니다. 그 결과 없이 답하거나 나중에 다시 시도해 주세요."
"""바깥이 낸 실패를 이 호출에만 알리는 문구입니다.

프롬프트로 빼지 않는 이유는 모델의 행동을 바꾸려는 지시가 아니라 실패 사실 통보이기
때문입니다. 잡는 범위는 `tools/boundary.py`가 그은 선과 같습니다 — 우리 버그는 안 덮습니다.
"""

type ExecuteTool = Callable[[ToolCallRequest], Awaitable[ToolOutput]]
type Duplicate = Callable[[], Awaitable[str]]


def build_branch(tools: list[BaseTool], catalog: ToolCatalog, duplicate: Duplicate) -> Branch:
    bound = frozenset(each.name for each in tools)

    def claims_call(call: ToolCall) -> bool:
        """바인딩한 이름만 맡습니다. 모델이 지어낸 이름은 거절 갈래로 갑니다."""
        return call.get("name") in bound

    return Branch(
        name=NODE, graph=_build_tool_node(tools, catalog, duplicate), claims_call=claims_call
    )


def _build_tool_node(tools: list[BaseTool], catalog: ToolCatalog, duplicate: Duplicate) -> ToolNode:
    async def execute_once(request: ToolCallRequest, execute: ExecuteTool) -> ToolOutput:
        context = cast(AgentContext, request.runtime.context)
        call = request.tool_call
        mark = fingerprint(call.get("name"), call.get("args"))
        if mark in context.executed_tools:
            return refuse_call(call, await duplicate())
        # 형제 호출이 같은 조회를 동시에 시작하지 못하게 실행 전에 예약합니다.
        # 여기까지 `await`가 없어서 그 사이에 다른 호출이 끼어들 수 없습니다.
        context.executed_tools.add(mark)
        with context.metrics.stage(TOOL):
            try:
                output = await execute(request)
            except DomainError as exc:
                context.executed_tools.discard(mark)
                logger.warning(
                    "직결 도구가 실패했습니다: tool=%s error_type=%s %s",
                    call.get("name"),
                    type(exc).__name__,
                    failure_where(exc),
                )
                return refuse_call(call, UNAVAILABLE, status="error")
        result = normalize_output(catalog, output)
        # 실패한 것은 반복이 아니라 재시도입니다. 성공한 조회만 기억에 남깁니다.
        if isinstance(result, ToolMessage) and result.status == "error":
            context.executed_tools.discard(mark)
        return result

    return ToolNode(tools, messages_key=MESSAGES, awrap_tool_call=execute_once)
