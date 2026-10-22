"""이력을 모델에게 넘기기 전에 접습니다.

`agent-design.md`의 세 겹 중 뒤 둘입니다. 첫 겹은 `tool_output.normalize_output`가 상태에
넣기 전에 이미 잘랐습니다.

checkpoint는 안 건드립니다. 접는 것은 이 호출에 실을 사본입니다. 상태를 접으면
되돌릴 수 없고 다음 턴에 더 접을 수도 없습니다.
"""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import is_bounded
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.rendering.data_tags import fence, notice

__all__ = ["ABORTED", "UNKNOWN_RESULT", "fold_history"]

ABORTED = "chat/history/aborted"
"""답 없는 `tool_call`에 채워 넣는 답입니다.

이게 없으면 그 대화가 영구히 죽습니다. 모델이 도구 호출을 내놓은 직후 스트림이
끊기면 checkpoint에 답 없는 `tool_call`이 남고, 다음 턴부터 첫 모델 호출이
`400 An assistant message with 'tool_calls' must be followed by tool messages`로
끝납니다. 사용자에게는 복구할 방법이 없습니다.

지우는 대신 채우는 이유는 무엇을 하려다 끊겼는지가 이력에 남아야 하기 때문입니다.
"""

UNKNOWN_RESULT = "chat/history/unknown_result"
"""승인된 쓰기가 들어 있을 수 있는 핸드오프가 끊겼을 때 `ABORTED` 대신 채우는 답입니다.

핸드오프 안의 승인과 도구 실행은 하위 그래프의 state 에만 있어 여기서 쓰기가 나갔는지 가를 수
없습니다. 「실행되지 않았다」고 하면 모델이 사용자의 재승인을 받아 같은 쓰기를 한 번 더 냅니다.
"""

DEMOTED = "chat/history/demoted"
FOLDED = "chat/history/folded"
_TOOL = "chat/history/tool"
"""문구 이름입니다. 본문은 `policies/phrases/<언어>.yml` 에 있고, 접은 결과는 `{tool}`, 접은 수는 `{count}` 를 채웁니다."""


def fold_history(
    messages: Sequence[AnyMessage],
    *,
    intact_turns: int,
    max_chars: int,
    phrases: Mapping[str, str],
) -> list[AnyMessage]:
    """이 호출에 실을 이력입니다. 원본은 안 바뀝니다.

    고치는 것이 접는 것보다 먼저입니다. 채워 넣은 답도 접기 대상이어야 예산 계산이
    맞습니다.

    예산은 부르는 쪽이 줍니다. 기본값을 두면 `profiles.yml` 의 `limits.history` 와
    정본이 둘이 되어, 한쪽만 고친 배포가 조용히 옛 값으로 돕니다.
    """
    answered = _with_missing_answers(_fence_unbounded(messages, phrases), phrases)
    return _fold_to_budget(_demote_old_results(answered, intact_turns, phrases), max_chars, phrases)


def _fence_unbounded(
    messages: Sequence[AnyMessage], phrases: Mapping[str, str]
) -> list[AnyMessage]:
    """경계 전에 저장된 도구 답을 통째로 자료로 감쌉니다. 원문의 `<notice>` 가 안내로 읽히지 않습니다."""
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
    """답 없는 `tool_call`마다 답을 채웁니다. 이유는 `ABORTED`에 있고, 핸드오프는 `UNKNOWN_RESULT` 입니다.

    답을 자리로 짝짓습니다. 이력 전체에서 `tool_call_id`를 모아 두면, 같은 id가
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
        answered.extend(_missing_answers(calls, {item.tool_call_id for item in block}, phrases))
    return answered


def _missing_answers(
    calls: Sequence[Any], responded: set[str], phrases: Mapping[str, str]
) -> Iterator[ToolMessage]:
    # 핸드오프 이름 규약의 임자(`handoff/tool.py`)가 오케스트레이터 패키지를 import 해서 늦게 가져옵니다.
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
    """최근 `intact_turns`개 턴의 도구 결과만 온전히 남깁니다.

    경계를 개수가 아니라 턴으로 잡습니다. 도구 결과를 뒤에서 세면 이번 턴이 도구를
    몇 번 부르느냐에 따라 경계가 접두사 중간으로 들어가고, 지난 턴에 온전했던 결과가
    이번 턴에 접힙니다. 그러면 이미 캐시에 올라간 구간이 매 턴 무효가 됩니다. 턴으로
    자르면 갈리는 자리가 꼬리 하나로 고정됩니다.
    """
    boundary = _turn_start(messages, intact_turns)
    return [
        _demoted_line(message, phrases)
        if index < boundary and isinstance(message, ToolMessage)
        else message
        for index, message in enumerate(messages)
    ]


def _turn_start(messages: Sequence[AnyMessage], intact_turns: int) -> int:
    """온전히 남길 구간이 시작되는 자리입니다. 사용자 발화가 턴의 시작입니다.

    턴이 그만큼 쌓이지 않았으면 아무것도 안 접습니다.
    """
    starts = [index for index, message in enumerate(messages) if isinstance(message, HumanMessage)]
    if len(starts) <= intact_turns:
        return 0
    return starts[-intact_turns]


def _demoted_line(message: ToolMessage, phrases: Mapping[str, str]) -> ToolMessage:
    """같은 `tool_call_id`를 지킵니다. 지우면 대응 없는 `tool_call`이 남습니다."""
    return ToolMessage(
        content=notice(phrases[DEMOTED].format(tool=message.name or phrases[_TOOL])),
        tool_call_id=message.tool_call_id,
        name=message.name,
        status=message.status,
    )


def _fold_to_budget(
    messages: list[AnyMessage], max_chars: int, phrases: Mapping[str, str]
) -> list[AnyMessage]:
    """앞에서부터 접어서 문턱 아래로 내립니다.

    자르는 자리를 사용자 발화로 맞춥니다. 도구 결과 중간에서 자르면 대응 없는
    `tool_call`이 남아 다음 모델 호출이 400으로 죽습니다.
    """
    if _text_size(messages) <= max_chars:
        return messages
    for cut in _cut_points(messages):
        tail = messages[cut:]
        if _text_size(tail) <= max_chars:
            return [SystemMessage(phrases[FOLDED].format(count=cut)), *tail]
    return messages


def _cut_points(messages: Sequence[AnyMessage]) -> list[int]:
    """자를 수 있는 자리입니다. 도구 호출 사슬을 끊지 않는 지점만 고릅니다."""
    return [
        index
        for index, message in enumerate(messages)
        if index > 0 and not isinstance(message, ToolMessage) and not _has_calls(message)
    ]


def _has_calls(message: AnyMessage) -> bool:
    return bool(getattr(message, "tool_calls", None))


def _text_size(messages: Sequence[AnyMessage]) -> int:
    """모델에게 실제로 실릴 텍스트만 셉니다.

    답이 블록 목록으로 올 때 통째로 문자열로 찍으면 JSON 껍데기와 추론 블록까지
    예산에 들어갑니다. 그러면 실제 대화보다 훨씬 일찍 앞부분을 접는데, 로그에는
    아무것도 안 남고 답 품질만 떨어집니다.
    """
    return sum(len(to_visible_text(message.content)) for message in messages)
