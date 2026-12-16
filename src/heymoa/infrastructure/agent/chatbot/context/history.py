"""이력을 모델에게 넘기기 전에 접습니다."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import is_bounded
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.rendering.data_tags import fence, notice

__all__ = ["ABORTED", "UNKNOWN_RESULT", "fold_history"]

ABORTED = "chat/history/aborted"
"""답 없는 `tool_call` 에 채워 넣는 답의 문구 이름입니다."""

UNKNOWN_RESULT = "chat/history/unknown_result"
"""승인된 쓰기가 들어 있을 수 있는 핸드오프가 끊겼을 때 `ABORTED` 대신 채우는 답의 문구 이름입니다."""

DEMOTED = "chat/history/demoted"
FOLDED = "chat/history/folded"
_TOOL = "chat/history/tool"
"""접은 도구 결과의 문구 이름입니다. 접은 결과는 `{tool}`, 접은 수는 `{count}` 에 채웁니다."""


def fold_history(
    messages: Sequence[AnyMessage],
    *,
    intact_turns: int,
    max_chars: int,
    phrases: Mapping[str, str],
) -> list[AnyMessage]:
    """이 호출에 실을 이력을 접어 돌려줍니다. 원본은 바꾸지 않습니다.

    빠진 답을 먼저 채운 뒤 접습니다. 예산은 부르는 쪽이 줍니다.
    """
    answered = _with_missing_answers(_fence_unbounded(messages, phrases), phrases)
    return _fold_to_budget(_demote_old_results(answered, intact_turns, phrases), max_chars, phrases)


def _fence_unbounded(
    messages: Sequence[AnyMessage], phrases: Mapping[str, str]
) -> list[AnyMessage]:
    """경계 전에 저장된 도구 답을 통째로 자료 태그로 감쌉니다."""
    return [
        message.model_copy(
            update={"content": fence(message.name or phrases[_TOOL], str(message.content))}
        )
        if isinstance(message, ToolMessage) and not is_bounded(message)
        else message
        for message in messages
    ]


def _with_missing_answers(
    messages: Sequence[AnyMessage], phrases: Mapping[str, str]
) -> list[AnyMessage]:
    """답 없는 `tool_call` 마다 답을 채웁니다. 핸드오프는 `UNKNOWN_RESULT`, 나머지는 `ABORTED` 로 채웁니다."""
    answered: list[AnyMessage] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        answered.append(message)
        index += 1
        calls = getattr(message, "tool_calls", None) or []
        if not calls:
            continue
        block: list[ToolMessage] = []
        while index < len(messages):
            following = messages[index]
            if not isinstance(following, ToolMessage):
                break
            block.append(following)
            index += 1
        answered.extend(block)
        answered.extend(_missing_answers(calls, {item.tool_call_id for item in block}, phrases))
    return answered


def _missing_answers(
    calls: Sequence[Any], responded: set[str], phrases: Mapping[str, str]
) -> Iterator[ToolMessage]:
    from heymoa.infrastructure.agent.chatbot.branches.handoff.tool import is_handoff

    for call in calls:
        call_id = str(call.get("id") or "")
        if call_id and call_id not in responded:
            name = call.get("name")
            unknown = isinstance(name, str) and is_handoff(name)
            yield ToolMessage(
                content=notice(phrases[UNKNOWN_RESULT if unknown else ABORTED]),
                tool_call_id=call_id,
                name=name,
                status="error",
            )


def _demote_old_results(
    messages: Sequence[AnyMessage], intact_turns: int, phrases: Mapping[str, str]
) -> list[AnyMessage]:
    """최근 `intact_turns` 개 턴의 도구 결과만 온전히 남기고 앞의 것은 접습니다."""
    boundary = _turn_start(messages, intact_turns)
    return [
        _demoted_line(message, phrases)
        if index < boundary and isinstance(message, ToolMessage)
        else message
        for index, message in enumerate(messages)
    ]


def _turn_start(messages: Sequence[AnyMessage], intact_turns: int) -> int:
    """온전히 남길 구간이 시작되는 자리를 돌려줍니다. 사용자 발화가 턴의 시작입니다.

    Returns:
        턴이 그만큼 쌓이지 않았으면 0 입니다.
    """
    starts = [index for index, message in enumerate(messages) if isinstance(message, HumanMessage)]
    if len(starts) <= intact_turns:
        return 0
    return starts[-intact_turns]


def _demoted_line(message: ToolMessage, phrases: Mapping[str, str]) -> ToolMessage:
    """도구 결과를 한 줄로 접습니다. `tool_call_id` 는 그대로 둡니다."""
    return ToolMessage(
        content=notice(phrases[DEMOTED].format(tool=message.name or phrases[_TOOL])),
        tool_call_id=message.tool_call_id,
        name=message.name,
        status=message.status,
    )


def _fold_to_budget(
    messages: list[AnyMessage], max_chars: int, phrases: Mapping[str, str]
) -> list[AnyMessage]:
    """앞에서부터 사용자 발화 단위로 접어 문턱 아래로 내립니다."""
    if _text_size(messages) <= max_chars:
        return messages
    for cut in _cut_points(messages):
        tail = messages[cut:]
        if _text_size(tail) <= max_chars:
            return [SystemMessage(phrases[FOLDED].format(count=cut)), *tail]
    return messages


def _cut_points(messages: Sequence[AnyMessage]) -> list[int]:
    """도구 호출 사슬을 끊지 않고 자를 수 있는 자리를 돌려줍니다."""
    return [
        index
        for index, message in enumerate(messages)
        if index > 0 and not isinstance(message, ToolMessage) and not _has_calls(message)
    ]


def _has_calls(message: AnyMessage) -> bool:
    return bool(getattr(message, "tool_calls", None))


def _text_size(messages: Sequence[AnyMessage]) -> int:
    """모델에게 실제로 실릴 텍스트의 길이를 셉니다."""
    return sum(len(to_visible_text(message.content)) for message in messages)
