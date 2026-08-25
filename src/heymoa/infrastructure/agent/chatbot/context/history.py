"""이력을 모델에게 넘기기 전에 접습니다.

`agent-design.md`의 세 겹 중 뒤 둘입니다. 첫 겹은 `tool_output.normalize`가 상태에
넣기 전에 이미 잘랐습니다.

**checkpoint는 안 건드립니다.** 접는 것은 이 호출에 실을 사본입니다. 상태를 접으면
되돌릴 수 없고 다음 턴에 더 접을 수도 없습니다.
"""

from collections.abc import Iterator, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, SystemMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.text import text_of

__all__ = ["ABORTED", "DEMOTE_AFTER", "MAX_HISTORY_CHARS", "fold"]

ABORTED = "(이 도구는 실행되지 않았습니다. 앞선 대화가 중간에 끊겼습니다)"
"""답 없는 `tool_call`에 채워 넣는 답입니다.

**이게 없으면 그 대화가 영구히 죽습니다.** 모델이 도구 호출을 내놓은 직후 스트림이
끊기면 checkpoint에 답 없는 `tool_call`이 남고, 다음 턴부터 첫 모델 호출이
`400 An assistant message with 'tool_calls' must be followed by tool messages`로
끝납니다. 사용자에게는 복구할 방법이 없습니다.

지우는 대신 채우는 이유는 무엇을 하려다 끊겼는지가 이력에 남아야 하기 때문입니다.
"""

DEMOTE_AFTER = 4
"""이만큼 뒤로 밀린 도구 결과는 한 줄로 강등합니다.

모델이 방금 부른 결과는 온전히 봐야 하고, 넷쯤 지난 검색 결과는 "무엇을 찾았다"만
남으면 됩니다. 온전히 두면 checkpoint에 쌓인 결과가 매 턴 프리필에 다시 실립니다.
"""

DEMOTED = "({tool} 결과는 오래돼서 접었습니다. 필요하면 다시 부르세요)"

MAX_HISTORY_CHARS = 24_000
"""이력이 이 크기를 넘으면 앞부분을 한 메시지로 접습니다.

전사(약 2만 토큰)와 따로 셉니다. 이력만으로 이 크기를 넘는 대화는 앞쪽이 이미
답에 안 쓰이는 구간입니다.
"""

FOLDED = "(앞선 대화 {count}개는 길어서 접었습니다. 이어지는 내용만 남겼습니다)"


def fold(
    messages: Sequence[AnyMessage],
    *,
    demote_after: int = DEMOTE_AFTER,
    max_chars: int = MAX_HISTORY_CHARS,
) -> list[AnyMessage]:
    """이 호출에 실을 이력입니다. 원본은 안 바뀝니다.

    **고치는 것이 접는 것보다 먼저입니다.** 채워 넣은 답도 접기 대상이어야 예산 계산이
    맞습니다.
    """
    return _summarize(_demote(_answered(messages), demote_after), max_chars)


def _answered(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """답 없는 `tool_call`마다 답을 채웁니다. 이유는 `ABORTED`에 있습니다.

    **답을 자리로 짝짓습니다.** 이력 전체에서 `tool_call_id`를 모아 두면, 같은 id가
    뒤에서 다시 쓰였을 때 앞선 답을 이번 호출의 답으로 잘못 읽습니다. 그러면 고쳐야 할
    호출을 그냥 지나칩니다.
    """
    answered: list[AnyMessage] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        answered.append(message)
        index += 1
        calls = getattr(message, "tool_calls", None) or []
        if not calls:
            continue
        # 호출 바로 뒤에 붙은 답들만 이 호출의 것입니다.
        block: list[ToolMessage] = []
        while index < len(messages):
            following = messages[index]
            if not isinstance(following, ToolMessage):
                break
            block.append(following)
            index += 1
        answered.extend(block)
        answered.extend(_missing(calls, {item.tool_call_id for item in block}))
    return answered


def _missing(calls: Sequence[Any], responded: set[str]) -> Iterator[ToolMessage]:
    for call in calls:
        call_id = str(call.get("id") or "")
        if call_id and call_id not in responded:
            yield ToolMessage(
                content=ABORTED, tool_call_id=call_id, name=call.get("name"), status="error"
            )


def _demote(messages: Sequence[AnyMessage], after: int) -> list[AnyMessage]:
    """뒤에서 `after`개 안에 든 도구 결과만 온전히 남깁니다."""
    kept: list[AnyMessage] = []
    seen_tools = 0
    for message in reversed(messages):
        if isinstance(message, ToolMessage):
            seen_tools += 1
            if seen_tools > after:
                kept.append(_one_line(message))
                continue
        kept.append(message)
    kept.reverse()
    return kept


def _one_line(message: ToolMessage) -> ToolMessage:
    """같은 `tool_call_id`를 지킵니다. 지우면 대응 없는 `tool_call`이 남습니다."""
    return ToolMessage(
        content=DEMOTED.format(tool=message.name or "도구"),
        tool_call_id=message.tool_call_id,
        name=message.name,
        status=message.status,
    )


def _summarize(messages: list[AnyMessage], max_chars: int) -> list[AnyMessage]:
    """앞에서부터 접어서 문턱 아래로 내립니다.

    **자르는 자리를 사용자 발화로 맞춥니다.** 도구 결과 중간에서 자르면 대응 없는
    `tool_call`이 남아 다음 모델 호출이 400으로 죽습니다.
    """
    if _size(messages) <= max_chars:
        return messages
    for cut in _boundaries(messages):
        tail = messages[cut:]
        if _size(tail) <= max_chars:
            return [SystemMessage(FOLDED.format(count=cut)), *tail]
    return messages


def _boundaries(messages: Sequence[AnyMessage]) -> list[int]:
    """자를 수 있는 자리입니다. 도구 호출 사슬을 끊지 않는 지점만 고릅니다."""
    return [
        index
        for index, message in enumerate(messages)
        if index > 0 and not isinstance(message, ToolMessage) and not _has_calls(message)
    ]


def _has_calls(message: AnyMessage) -> bool:
    return bool(getattr(message, "tool_calls", None))


def _size(messages: Sequence[AnyMessage]) -> int:
    """모델에게 실제로 실릴 텍스트만 셉니다.

    답이 블록 목록으로 올 때 통째로 문자열로 찍으면 JSON 껍데기와 추론 블록까지
    예산에 들어갑니다. 그러면 실제 대화보다 훨씬 일찍 앞부분을 접는데, 로그에는
    아무것도 안 남고 답 품질만 떨어집니다.
    """
    return sum(len(text_of(message.content)) for message in messages)
