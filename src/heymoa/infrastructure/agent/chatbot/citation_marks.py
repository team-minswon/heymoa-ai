"""답의 인용 표식을 읽고 걷어냅니다.

모델은 근거에서 가져온 사실을 적은 줄 끝에 그 근거의 번호표를 `[N3]` 처럼 붙입니다. 표식은
checkpoint 의 이력에만 남고 사용자에게 흘리는 본문과 server 가 저장하는 답에서는 걷어냅니다.
표식 모양은 어디서든 걷습니다 — 사용자가 붙여 넣은 글의 `[N3]` 도 사라지는 것은 받아들인 손실입니다.

스트림 조각은 표식 가운데서 갈릴 수 있습니다(`[N` / `3]`). 그래서 `MarkStripper` 가 표식이 될 수
있는 꼬리만 붙잡아 두고, 흘린 것을 이은 결과가 `strip_marks` 로 한꺼번에 걷은 것과 같게 합니다.
"""

import re
from collections.abc import Callable, Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text

__all__ = ["MarkStripper", "cited_answer", "claims_of", "strip_marks"]

_LABEL = re.compile(r"[NPKRED]\d+")

_MARK = re.compile(r"[ \t]?\[[NPKRED]\d+(?:\s*,\s*[NPKRED]\d+)*\]")
"""표식 하나와 바로 앞 공백 하나입니다. 줄바꿈은 먹지 않습니다."""

_BARE_TAIL = re.compile(r"(?<![0-9A-Za-z])[NPKRED]\d*$")
"""더 받으면 맨 번호가 될 수 있는 꼬리입니다(`N` · `N1` 뒤에 숫자가 더 올 수 있음)."""

_PARTIAL = re.compile(r"[ \t]?(?:\[(?:[NPKRED]\d*(?:\s*,\s*[NPKRED]?\d*)*\s*)?)?")
"""더 받으면 표식이 될 수도 있는 꼬리입니다. 넉넉하게 받아도 됩니다 — 더 붙잡을 뿐입니다."""

MAX_MARK_CHARS = 32
"""스트림이 붙잡아 두는 글자 수의 상한입니다. 이보다 긴 것은 표식으로 보지 않고 그대로 둡니다.

`[N9999, K9999]` 가 14자라 여유가 있습니다. 상한이 없으면 닫히지 않은 `[N1, N2, …` 가 답을 끝까지 붙잡습니다.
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


class MarkStripper:
    """스트림 조각에서 표식을 걷고 맨 번호를 화면 말로 바꿉니다. 답 하나마다 `flush` 로 끝냅니다."""

    def __init__(self, rename: Callable[[str], str] = lambda text: text) -> None:
        self._held = ""
        self._last = ""
        """이미 흘린 마지막 글자입니다. 다음 조각 첫머리의 번호가 앞 글자에 붙은 말(`IDN1`)인지 가릅니다."""
        self._rename = rename
        """맨 번호(`N1`)를 화면 말로 바꿉니다. 조각 사이에서 갈린 번호는 꼬리로 붙잡았다가 바꿉니다."""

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
        """답이 끝났습니다. 붙잡은 꼬리는 닫히지 않은 것이라 이름만 바꿔 흘립니다."""
        held, self._held = self._held, ""
        return self._renamed(held)

    def _renamed(self, text: str) -> str:
        """앞 글자를 붙여 바꾼 뒤 떼어냅니다. 한꺼번에 바꾼 결과와 같아야 저장되는 답이 흘린 답과 같습니다."""
        if not text:
            return text
        renamed = self._rename(self._last + text)[len(self._last) :]
        self._last = renamed[-1]
        return renamed


def _held_from(text: str) -> int:
    """표식이 될 수 있는 꼬리가 시작하는 자리입니다. 없으면 끝입니다."""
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
