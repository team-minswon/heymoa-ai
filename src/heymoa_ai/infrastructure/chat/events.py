"""그래프가 낸 것을 도메인 이벤트로 옮깁니다.

**그래프 조립과 바뀌는 이유가 다릅니다.** 여기는 계약(SSE 이벤트)이 바뀔 때 바뀌고,
`graph.py`는 흐름이 바뀔 때 바뀝니다.
"""

import logging
import re
from collections.abc import Iterator
from dataclasses import replace
from typing import Any, overload

import openai
from langchain_core.messages import AIMessageChunk, BaseMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from heymoa_ai.application.errors import CONTEXT_UNAVAILABLE, INTERNAL, LLM_PROVIDER_ERROR
from heymoa_ai.domain.entities.chat import ChatTurnEvent, ToolFinished, ToolStarted, TurnFailed
from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.infrastructure.chat.approval_gate import summarize
from heymoa_ai.infrastructure.chat.tools.registry import clamp, contract_name
from heymoa_ai.infrastructure.chat.tools.result import ToolResult

__all__ = ["clamped", "failed", "mark_failure", "text_of", "tool_events"]

logger = logging.getLogger(__name__)


def text_of(chunk: Any) -> str:
    """멀티모달 content는 리스트로 옵니다. 문자열만 이어붙입니다."""
    if not isinstance(chunk, AIMessageChunk):
        return ""
    content = chunk.content
    if isinstance(content, str):
        return content
    return "".join(part for part in content if isinstance(part, str))


def failed(chat_id: str, exc: BaseException) -> TurnFailed:
    """실패를 계약 코드로 옮깁니다.

    **예외 원문을 `message`에 넣지 않습니다.** 계약이 "UI 표시 가능한 사유"라고 정했는데
    `the connection is closed` 같은 영문이 그대로 유저 화면에 뜹니다. 원문은 로그에만.
    """
    if isinstance(exc, GraphRecursionError):
        logger.warning("도구 루프가 한계를 넘었습니다: chat_id=%s", chat_id)
        return TurnFailed(code=INTERNAL, message="자료를 너무 많이 찾다가 멈췄습니다")
    if isinstance(exc, ContextUnavailableError):
        logger.warning("컨텍스트를 못 가져왔습니다: chat_id=%s %s", chat_id, exc)
        return TurnFailed(code=CONTEXT_UNAVAILABLE, message="회의 컨텍스트를 가져오지 못했습니다")
    logger.exception("채팅 턴이 실패했습니다: chat_id=%s", chat_id, exc_info=exc)
    if isinstance(exc, openai.OpenAIError):
        return TurnFailed(code=LLM_PROVIDER_ERROR, message="답변을 만들지 못했습니다")
    return TurnFailed(code=INTERNAL, message="일시적인 오류가 났습니다")


def tool_events(update: Any, seen: set[str], tools_node: str) -> Iterator[ChatTurnEvent]:
    """`updates`에서 도구 사건을 뽑습니다.

    `agent` 노드가 tool_call을 내면 `ToolStarted`, `tools` 노드가 `ToolMessage`를 돌려주면
    `ToolFinished`입니다. **`seen`으로 거르는 이유**는 `interrupt()` 재개 때 노드가 처음부터
    다시 실행돼서 같은 tool_call이 두 번 흘러오기 때문입니다.
    """
    if not isinstance(update, dict):
        return
    for node, payload in update.items():
        if not isinstance(payload, dict):
            continue
        for message in payload.get("messages", []) or []:
            for call in getattr(message, "tool_calls", []) or []:
                call_id = str(call.get("id"))
                if call_id in seen:
                    continue
                seen.add(call_id)
                yield ToolStarted(
                    tool_call_id=call_id,
                    tool=contract_name(str(call["name"])),
                    summary=summarize(call),
                )
            if node == tools_node and isinstance(message, ToolMessage):
                yield _finished(message)


@overload
def clamped(message: ToolMessage) -> ToolMessage: ...


@overload
def clamped(message: BaseMessage) -> BaseMessage: ...


def clamped(message: BaseMessage) -> BaseMessage:
    """도구 결과를 그 도구의 상한까지 줄입니다.

    **한 곳에서 합니다.** 예전에는 `notes_read`만 자기 안에서 8000자로 잘랐고 나머지는
    무제한이었습니다. 도구가 늘 때마다 자르는 것을 기억해야 하면 언젠가 빠뜨립니다.

    **`artifact`도 같이 줄입니다.** `content`만 줄이면 `ToolResult.text`에 원문이 남고,
    그것도 checkpoint에 저장돼서 크기 상한이 실제로는 동작하지 않습니다.
    """
    if not isinstance(message, ToolMessage):
        return message
    content = str(message.content)
    shortened = clamp(str(message.name or ""), content)
    if shortened == content:
        return message
    result = ToolResult.of(message.artifact)
    return ToolMessage(
        content=shortened,
        tool_call_id=message.tool_call_id,
        name=message.name,
        artifact=replace(result, text=shortened) if result is not None else message.artifact,
        status=message.status,
    )


@overload
def mark_failure(message: ToolMessage) -> ToolMessage: ...


@overload
def mark_failure(message: BaseMessage) -> BaseMessage: ...


def mark_failure(message: BaseMessage) -> BaseMessage:
    """도구가 알린 실패를 `ToolMessage.status`로 옮깁니다.

    **`ToolNode`는 예외를 잡았을 때만 status를 error로 둡니다.** 우리 도구는 실패를
    반환값으로 알리므로(예외로 올리면 턴이 죽습니다) 여기서 한 번 더 표시합니다.
    성패는 `artifact`에 있고 `content`는 모델이 읽을 문구뿐입니다.
    """
    if not isinstance(message, ToolMessage):
        return message
    result = ToolResult.of(message.artifact)
    if result is None or not result.failed:
        return message
    return ToolMessage(
        content=message.content,
        tool_call_id=message.tool_call_id,
        name=message.name,
        artifact=result,
        status="error",
    )


_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_ID_LABEL_PATTERN = re.compile(rf"\s*[·,]?\s*\S*id\s*[:=]\s*{_UUID}", re.IGNORECASE)
_UUID_PATTERN = re.compile(_UUID)


def _redact_ids(text: str) -> str:
    """SSE로 나가는 요약에서 UUID 형태의 내부 id를 지웁니다.

    `linear_list_teams`·`linear_list_projects`는 모델이 다음 도구 호출(`team_id` 등)에
    써야 해서 `ToolMessage.content`에는 id를 그대로 담습니다 — 여기서 건드리는 건 그 문자열이
    아니라 `_finished`가 SSE `summary`로 잘라내는 **복사본**입니다. spec의 성공 기준
    "UUID를 사용자에게 노출하지 않는다"를 요약 쪽에서만 지킵니다.

    `· id: <uuid>` 형태를 통째로 지우고, 그 라벨 없이 UUID만 박혀 있어도 한 번 더 지웁니다 —
    다음에 추가되는 조회 도구가 라벨을 안 붙여도 안전하도록 표준 UUID 형식 자체를 봅니다.
    이슈 identifier(`APP-1`)·URL은 이 형식이 아니라 그대로 남습니다.
    """
    return _UUID_PATTERN.sub("", _ID_LABEL_PATTERN.sub("", text))


def _finished(message: ToolMessage) -> ToolFinished:
    """도구가 실패해도 **스트림은 계속됩니다.** 401이 여기로 옵니다.

    `ToolNode`는 예외를 다시 던지므로, 여기 오는 실패는 도구가 반환값으로 알린 것뿐입니다.

    **`url`을 본문에서 찾지 않습니다.** 예전에는 `http`로 시작하는 첫 단어를 집었는데,
    조회 결과에 섞인 남의 링크가 "만든 리소스"로 나갔습니다. 이제 도구가 명시합니다.
    """
    result = ToolResult.of(message.artifact)
    failed = message.status == "error" or (result is not None and result.failed)
    return ToolFinished(
        tool_call_id=str(message.tool_call_id),
        status="error" if failed else "success",
        summary=_redact_ids(str(message.content))[:200],
        url=result.url if result is not None else None,
    )
