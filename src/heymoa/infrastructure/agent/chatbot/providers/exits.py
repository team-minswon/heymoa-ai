"""provider 루프가 멈추는 조건입니다. 도구를 더 안 부름, 단계 한도, 헛돎, 연속 실패 넷입니다."""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from heymoa.domain.value_objects.chat.tool_call import fingerprint

__all__ = [
    "FAILED",
    "OVER_STEPS",
    "REPEATED",
    "consecutive_failures",
    "executed_note",
    "is_repeating",
    "stop_reason",
]

REPEATED = "같은 도구를 같은 인자로 다시 불러 중단했습니다."
FAILED = "도구가 잇달아 실패해 중단했습니다."
OVER_STEPS = "작업 단계 한도를 넘겨 중단했습니다."


def is_repeating(messages: Sequence[AnyMessage]) -> bool:
    """마지막 호출이 앞에서 이미 같은 인자로 나갔는지 봅니다."""
    calls = [
        call
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]
    if len(calls) < 2:
        return False
    last = _fingerprint_of(calls[-1])
    return any(_fingerprint_of(call) == last for call in calls[:-1])


def consecutive_failures(messages: Sequence[AnyMessage]) -> int:
    """뒤에서부터 이어지는 실패의 수를 셉니다. 거절은 실패로 세지 않습니다."""
    count = 0
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            continue
        if message.status != "error":
            break
        count += 1
    return count


def stop_reason(messages: Sequence[AnyMessage], max_failures: int) -> str:
    """멈춘 사유를 돌려줍니다. 라우팅과 같은 판정을 씁니다."""
    if is_repeating(messages):
        return REPEATED
    if consecutive_failures(messages) >= max_failures:
        return FAILED
    return OVER_STEPS


def executed_note(messages: Sequence[AnyMessage]) -> str:
    """마지막 모델 호출 뒤에 실제로 실행된 것들을 적습니다."""
    tail: list[ToolMessage] = []
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            break
        tail.append(message)
    if not tail:
        return ""
    lines = "\n".join(f"- {message.name}: {message.content}" for message in reversed(tail))
    return f"이미 실행된 것입니다:\n{lines}"


def _fingerprint_of(call: Mapping[str, Any]) -> str:
    return fingerprint(call.get("name"), call.get("args"))
