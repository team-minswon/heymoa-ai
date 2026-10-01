"""답의 인용 표식을 읽고 걷어냅니다.

모델은 근거에서 가져온 사실을 적은 줄 끝에 그 근거의 번호표를 `[N3]` 처럼 붙입니다. 표식은
checkpoint 의 이력에만 남고 사용자에게 흘리는 본문과 server 가 저장하는 답에서는 걷어냅니다.
표식 모양은 어디서든 걷습니다 — 사용자가 붙여 넣은 글의 `[N3]` 도 사라지는 것은 받아들인 손실입니다.
"""

import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text

__all__ = ["cited_answer", "claims_of", "strip_marks"]

_LABEL = re.compile(r"[NPKRED]\d+")

_MARK = re.compile(r"[ \t]?\[[NPKRED]\d+(?:\s*,\s*[NPKRED]\d+)*\]")
"""표식 하나와 바로 앞 공백 하나입니다. 줄바꿈은 먹지 않습니다."""

MAX_MARK_CHARS = 32
"""표식으로 보는 글자 수의 상한입니다. 이보다 긴 것은 표식으로 보지 않고 그대로 둡니다.

`[N9999, K9999]` 가 14자라 여유가 있습니다.
"""


def strip_marks(text: str) -> str:
    """표식을 걷은 본문입니다."""
    return _MARK.sub(_drop, text)


def claims_of(text: str) -> tuple[tuple[str, ...], ...]:
    """걷어낸 뒤에도 글자가 남는 줄마다, 그 줄에 붙은 번호표입니다. 줄 규칙은 주장 판정과 같습니다."""
    return tuple(tuple(_labels(line)) for line in text.splitlines() if strip_marks(line).strip())


def cited_answer(messages: Sequence[AnyMessage]) -> str:
    """이번 턴 오케스트레이터 답의 표식 있는 전문입니다. 이번 턴은 마지막 사람 말 뒤입니다."""
    start = max(
        (at for at, each in enumerate(messages) if isinstance(each, HumanMessage)), default=-1
    )
    # 도구를 같이 부른 응답의 글은 계획 문장이라 답이 아닙니다.
    texts = (
        to_visible_text(each.content)
        for each in messages[start + 1 :]
        if isinstance(each, AIMessage) and not each.tool_calls
    )
    # 답이 여럿이면 문장 하나로 읽혀 인용 대조가 어긋납니다. 스트림처럼 줄로 가릅니다.
    return "\n".join(text for text in texts if text)


def _drop(match: re.Match[str]) -> str:
    mark = match.group(0)
    return "" if len(mark) <= MAX_MARK_CHARS else mark


def _labels(line: str) -> list[str]:
    return [
        label
        for mark in _MARK.finditer(line)
        if len(mark.group(0)) <= MAX_MARK_CHARS
        for label in _LABEL.findall(mark.group(0))
    ]
