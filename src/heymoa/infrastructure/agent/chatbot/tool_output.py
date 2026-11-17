"""도구 결과를 상태에 넣기 전에 다듬는 자리. 직결과 provider가 같이 씁니다.

둘이 따로 다듬으면 상한과 성패 판정이 갈립니다. 갈리면 같은 도구가 어디서
불렸는지에 따라 다른 크기로 checkpoint에 남습니다.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from typing import Any, cast, overload

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphBubbleUp
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.rendering.data_tags import fence, notice
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext

__all__ = [
    "BOUNDARY_MARK",
    "UNAVAILABLE",
    "ExecuteTool",
    "ToolOutput",
    "build_sequential_tools",
    "execute_isolated",
    "is_bounded",
    "normalize_output",
    "refuse_call",
]

logger = logging.getLogger(__name__)

type ToolOutput = ToolMessage | Command[object]
type ExecuteTool = Callable[[ToolCallRequest], Awaitable[ToolOutput]]

UNAVAILABLE = (
    "바깥 실패로 이 호출의 결과를 받지 못했습니다. 같은 정보를 얻으려고 이 호출을 반복하거나 "
    "검색어만 바꾸지 않습니다. 이미 받은 근거로 확인한 내용과 실패한 범위를 보고합니다. "
    "다른 정상 도구로 읽을 구체적인 미확인 대상이 있을 때만 그 범위에서 계속합니다."
)

BOUNDARY_MARK = "heymoa_boundary"
"""heymoa 가 태그를 정한 도구 답이라는 표시입니다. `additional_kwargs` 에 답니다.

본문이 아니라 메시지 필드라 전사나 바깥 응답이 흉내 내지 못합니다. 표시가 없는 답은
이 경계 전에 checkpoint 에 남은 것이라 모델에 넘길 때 통째로 자료로 감쌉니다(`fold_history`)."""


def build_sequential_tools(node: ToolNode, messages_key: str) -> Node:
    """한 응답의 도구를 순서대로 실행하며 기존 승인·오류 처리를 유지합니다."""

    async def run(state: dict[str, Any], config: RunnableConfig) -> Any:
        updates: list[Any] = []
        for call in state[messages_key][-1].tool_calls:
            result = await node.ainvoke(
                {"__type": "tool_call_with_context", "tool_call": call, "state": state},
                config,
            )
            updates.extend(result if isinstance(result, list) else [result])
        if any(isinstance(update, Command) for update in updates):
            return updates
        return {messages_key: [message for update in updates for message in update[messages_key]]}

    return run


def is_bounded(message: ToolMessage) -> bool:
    return message.additional_kwargs.get(BOUNDARY_MARK) is True


def refuse_call(
    call: Mapping[str, object], content: str, *, status: str = "success", shown: str = ""
) -> ToolMessage:
    """실행하지 않고 답만 답니다.

    답 없는 `tool_call`이 이력에 남으면 다음 모델 호출이 400으로 죽습니다.
    실행을 막는 것과 답을 안 하는 것은 다릅니다. 답은 heymoa 의 안내라 안내 태그로 감쌉니다.
    """
    return ToolMessage(
        content=notice(content),
        tool_call_id=str(call["id"]),
        name=str(call["name"]),
        status=status,
        # 화면 요약은 `shown` 입니다. 모델에게 쓴 안내(`content`)가 카드와 대화 이력에 서지 않게 가릅니다.
        artifact=ToolResult(text=content, outcome=shown) if shown else None,
        additional_kwargs={BOUNDARY_MARK: True},
    )


async def execute_isolated(
    request: ToolCallRequest, execute: ExecuteTool, lane: str
) -> ToolOutput | None:
    """도구 호출 하나를 실행하고, 실패하면 기록한 뒤 `None` 을 냅니다.

    실패한 호출 하나가 턴과 형제 호출을 끊지 않게 하는 경계입니다. 부르는 쪽은 `None` 이면
    `UNAVAILABLE` 로 답합니다. 우리 말로 옮겨진 실패(`DomainError`)는 경고, 그 밖은 결함이라
    traceback 을 남깁니다. 승인 대기 같은 그래프 제어 신호는 실패가 아니라 그대로 올립니다.
    """
    call = request.tool_call
    try:
        return await execute(request)
    except GraphBubbleUp:
        raise
    except DomainError as exc:
        logger.warning(
            "%s 도구가 실패했습니다: tool=%s error_type=%s %s",
            lane,
            call.get("name"),
            type(exc).__name__,
            failure_where(exc),
        )
    except Exception as exc:
        logger.exception(
            "%s 도구가 예기치 않게 실패했습니다: tool=%s error_type=%s",
            lane,
            call.get("name"),
            type(exc).__name__,
        )
    cast(AgentContext, request.runtime.context).metrics.count_tool_failure()
    return None


@overload
def normalize_output(catalog: ToolCatalog, output: ToolMessage) -> ToolMessage: ...


@overload
def normalize_output(catalog: ToolCatalog, output: Command[object]) -> Command[object]: ...


def normalize_output(catalog: ToolCatalog, output: ToolOutput) -> ToolOutput:
    """상한까지 줄이고 성패를 `status`에 싣습니다.

    성패가 문자열 규약이 아니라 `artifact`에 있습니다. 잘린 본문을 `artifact`에도
    같이 반영해서, 재개된 대화가 상한 전 본문을 보지 않게 합니다.

    성공한 결과는 자료 태그로, 실패는 안내 태그로 감쌉니다. 전사에 「다시 부르지 않습니다」가
    섞여 와도 자료 태그 안이라 호출 안내로 읽히지 않습니다. 실패에 딸린 바깥 서비스의 오류
    본문(`ToolResult.detail`)은 안내 태그에 넣지 않고 자료 태그로 뒤에 붙입니다. 성공에 딸린
    안내(`ToolResult.notice`)는 반대로 자료 뒤에 안내 태그로 붙습니다.
    """
    if not isinstance(output, ToolMessage):
        return output
    name = str(output.name or "")
    clamped = catalog.clamp_result(name, str(output.content))
    result = ToolResult.from_artifact(output.artifact)
    failed = output.status == "error" or (result is not None and result.failed)
    content = _failure(name, clamped, result) if failed else _success(name, clamped, result)
    return ToolMessage(
        content=content,
        tool_call_id=output.tool_call_id,
        name=output.name,
        artifact=replace(result, text=content) if result is not None else output.artifact,
        status="error" if failed else "success",
        additional_kwargs={BOUNDARY_MARK: True},
    )


def _success(name: str, text: str, result: ToolResult | None) -> str:
    evidence = fence(name, text)
    return (
        f"{evidence}\n{notice(result.notice)}" if result is not None and result.notice else evidence
    )


def _failure(name: str, guidance: str, result: ToolResult | None) -> str:
    detail = fence(name, result.detail) if result is not None else ""
    return f"{notice(guidance)}\n{detail}" if detail else notice(guidance)
