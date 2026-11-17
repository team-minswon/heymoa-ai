"""답의 인용 표식을 읽고 걷어냅니다."""

import re
from collections.abc import Callable, Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text

__all__ = ["MarkStripper", "cited_answer", "claims_of", "strip_marks"]

_LABEL = re.compile(r"[NPKRED]\d+")

_MARK = re.compile(r"[ \t]?\[[NPKRED]\d+(?:\s*,\s*[NPKRED]\d+)*\]")
"""표식 하나와 바로 앞 공백 하나입니다. 줄바꿈은 먹지 않습니다."""

_BARE_TAIL = re.compile(r"(?<![0-9A-Za-z])[NPKRED]\d*$")
"""더 받으면 맨 번호가 될 수 있는 꼬리입니다."""

_PARTIAL = re.compile(r"[ \t]?(?:\[(?:[NPKRED]\d*(?:\s*,\s*[NPKRED]?\d*)*\s*)?)?")
"""더 받으면 표식이 될 수도 있는 꼬리입니다."""

MAX_MARK_CHARS = 32
"""스트림이 붙잡아 두는 글자 수의 상한입니다. 이보다 긴 것은 표식으로 보지 않습니다."""


def strip_marks(text: str) -> str:
    """표식을 걷은 본문을 돌려줍니다."""
    return _MARK.sub(_drop, text)


def claims_of(text: str) -> tuple[tuple[str, ...], ...]:
    """걷어낸 뒤에도 글자가 남는 줄마다 그 줄에 붙은 번호표를 돌려줍니다."""
    return tuple(tuple(_labels(line)) for line in text.splitlines() if strip_marks(line).strip())


def cited_answer(messages: Sequence[AnyMessage]) -> str:
    """이번 턴 오케스트레이터 답의 표식 있는 전문을 돌려줍니다."""
    start = max(
        (at for at, each in enumerate(messages) if isinstance(each, HumanMessage)), default=-1
    )
    texts = (
        to_visible_text(each.content)
        for each in messages[start + 1 :]
        if isinstance(each, AIMessage) and not each.tool_calls
    )
    return "\n".join(text for text in texts if text)


class MarkStripper:
    """스트림 조각에서 표식을 걷고 맨 번호를 화면 말로 바꿉니다. 답 하나마다 `flush` 로 끝냅니다."""

    def __init__(self, rename: Callable[[str], str] = lambda text: text) -> None:
        self._held = ""
        self._last = ""
        """이미 흘린 마지막 글자입니다."""
        self._rename = rename
        """맨 번호(`N1`)를 화면 말로 바꿉니다."""

    def feed(self, chunk: str) -> str:
        """흘려도 되는 만큼을 돌려줍니다. 표식이나 번호가 될 수 있는 꼬리는 다음 조각까지 붙잡습니다."""
        text = self._held + chunk
        cut = _held_from(text)
        if bare := _BARE_TAIL.search(text, 0, cut):
            cut = bare.start()
        released, self._held = self._renamed(strip_marks(text[:cut])), text[cut:]
        if len(self._held) >= MAX_MARK_CHARS:
            released, self._held = released + self._renamed(self._held), ""
        return released

    def flush(self) -> str:
        """답을 끝냅니다. 붙잡은 꼬리는 이름만 바꿔 흘립니다."""
        held, self._held = self._held, ""
        return self._renamed(held)

    def _renamed(self, text: str) -> str:
        """앞 글자를 붙여 바꾼 뒤 떼어냅니다."""
        if not text:
            return text
        renamed = self._rename(self._last + text)[len(self._last) :]
        self._last = renamed[-1]
        return renamed


def _held_from(text: str) -> int:
    """표식이 될 수 있는 꼬리가 시작하는 자리를 돌려줍니다. 없으면 끝입니다."""
    start = max(0, len(text) - MAX_MARK_CHARS)
    return next(at for at in range(start, len(text) + 1) if _PARTIAL.fullmatch(text, at))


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
