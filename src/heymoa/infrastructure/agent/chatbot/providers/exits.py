"""provider 루프가 언제 멈추나.

넷입니다. 도구를 더 안 부름, 단계 한도(`max_steps`), 헛돎, 연속 실패.
`max_steps`만 데이터이고 나머지 셋은 여기 코드가 봅니다.

**상태에 사유를 얹지 않습니다.** 판정이 전부 `provider_messages`만 보므로 라우팅과
중단 노드가 같은 함수를 다시 부르면 됩니다. 상태에 넣으면 라우팅과 사유가 갈릴 수
있고, 갈리면 "왜 멈췄나"가 거짓이 됩니다.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from heymoa.domain.value_objects.tool_call import fingerprint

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
    """마지막 호출이 앞에서 이미 같은 인자로 나갔나. provider가 헛도는 신호입니다."""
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
    """뒤에서부터 이어지는 실패의 수입니다. 성공이 하나 나오면 끊깁니다.

    거절은 실패가 아닙니다(`status="success"`). 거절을 여기서 세면 사용자가 막은
    작업을 provider가 설명할 기회 없이 끊깁니다.
    """
    count = 0
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            continue
        if message.status != "error":
            break
        count += 1
    return count


def stop_reason(messages: Sequence[AnyMessage], max_failures: int) -> str:
    """왜 멈췄나. 라우팅이 본 것과 같은 판정을 다시 봅니다."""
    if is_repeating(messages):
        return REPEATED
    if consecutive_failures(messages) >= max_failures:
        return FAILED
    return OVER_STEPS


def executed_note(messages: Sequence[AnyMessage]) -> str:
    """마지막 모델 호출 뒤에 실제로 실행된 것들입니다.

    사유만 올려보내면 이슈를 만든 뒤 중단한 턴이 오케스트레이터에게 "아무 일도
    없었다"로 보입니다. 그 보고를 받은 사용자는 같은 요청을 다시 합니다.
    """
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
