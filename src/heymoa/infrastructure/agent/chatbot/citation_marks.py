"""답의 인용 표식을 읽고 걷어냅니다.

모델은 근거에서 가져온 사실을 적은 줄 끝에 그 근거의 번호표를 `[N3]` 처럼 붙입니다. 표식은
checkpoint 의 이력에만 남고 사용자에게 흘리는 본문과 server 가 저장하는 답에서는 걷어냅니다.
표식 모양은 어디서든 걷습니다 — 사용자가 붙여 넣은 글의 `[N3]` 도 사라지는 것은 받아들인 손실입니다.

**번호를 명사로 쓴 자리는 남깁니다.** 조사가 바로 붙거나(`[K1]에서`) 화살표의 끝(`[K1] → [K2]`)에
선 번호는 걷으면 「출발점인에서」·「→ → →」 처럼 내용이 사라집니다. 판정은 표식 바로 앞 세 글자와
뒤 두 글자만 봅니다.

스트림 조각은 표식 가운데서 갈릴 수 있습니다(`[N` / `3]`). 그래서 `MarkStripper` 가 표식이 될 수
있는 꼬리와, 다 닫혔어도 뒤 글자를 아직 못 본 표식을 붙잡아 두고, 흘린 것을 이은 결과가
`strip_marks` 로 한꺼번에 걷은 것과 같게 합니다.
"""

import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text

__all__ = ["MarkStripper", "cited_answer", "claims_of", "strip_marks"]

_LABEL = re.compile(r"[NPKRED]\d+")

_MARK = re.compile(r"[ \t]?\[\s*[NPKRED]\d+(?:\s*,\s*[NPKRED]\d+)*\s*\]")
"""표식 하나와 바로 앞 공백 하나입니다. 줄바꿈은 먹지 않습니다. 괄호 안 앞뒤 공백(`[ D1 ]`)도 표식입니다."""

_PARTIAL = re.compile(
    r"[ \t]?(?:\[\s*(?:[NPKRED]\d+(?:\s*,\s*[NPKRED]\d+)*\s*\][ \t]?"
    r"|[NPKRED]\d*(?:\s*,\s*[NPKRED]?\d*)*\s*)?)?"
)
"""더 받으면 표식이 될 수도 있는 꼬리, 또는 뒤 글자를 아직 못 본 표식입니다. 넉넉하게 받아도
됩니다 — 더 붙잡을 뿐입니다."""

_NOUN_AFTER = re.compile(r"[가-힣]|[ \t]?→")
"""표식 바로 뒤가 조사이거나 화살표면 명사로 쓴 번호입니다."""

_ARROW_BEFORE = re.compile(r"→[ \t]?$")
_BARE_ARROW_BEFORE = re.compile(r"\][ \t]?→[ \t]?$")
_TEXT_AFTER = re.compile(r"[ \t]?\w")
"""화살표 뒤 번호라도, 화살표 앞이 내용이고 뒤에도 내용이 이어지면(`연기 → [K3] 동시 자동화`)
걷어도 읽힙니다. 화살표 앞이 번호면(`[K1] → [K2] 순서`) 번호끼리 이은 사슬이라 남깁니다."""

MAX_MARK_CHARS = 32
"""스트림이 붙잡아 두는 글자 수의 상한입니다. 이보다 긴 것은 표식으로 보지 않고 그대로 둡니다.

`[N9999, K9999]` 가 14자라 여유가 있습니다. 상한이 없으면 닫히지 않은 `[N1, N2, …` 가 답을 끝까지 붙잡습니다.
"""


def strip_marks(text: str) -> str:
    """표식을 걷은 본문입니다."""
    return _strip(text, len(text), "")


def claims_of(text: str) -> tuple[tuple[str, ...], ...]:
    """걷어낸 뒤에도 글자가 남는 줄마다, 그 줄에 붙은 번호표입니다. 줄 규칙은 주장 판정과 같습니다."""
    return tuple(tuple(_labels(line)) for line in text.splitlines() if strip_marks(line).strip())


def cited_answer(messages: Sequence[AnyMessage]) -> str:
    """이번 턴 오케스트레이터 답의 표식 있는 전문입니다. 이번 턴은 마지막 사람 말 뒤입니다."""
    start = max(
        (at for at, each in enumerate(messages) if isinstance(each, HumanMessage)), default=-1
    )
    return "".join(
        to_visible_text(each.content)
        for each in messages[start + 1 :]
        if isinstance(each, AIMessage)
    )


class MarkStripper:
    """스트림 조각에서 표식을 걷습니다. 답 하나마다 `flush` 로 끝냅니다."""

    def __init__(self) -> None:
        self._held = ""
        self._before = ""

    def feed(self, chunk: str) -> str:
        """흘려도 되는 만큼을 돌려줍니다. 표식이 될 수 있는 꼬리는 다음 조각까지 붙잡습니다."""
        text = self._held + chunk
        cut = _held_from(text)
        if len(text) - cut > MAX_MARK_CHARS + 1:
            cut = len(text)
        released = _strip(text, cut, self._before)
        self._held, self._before = text[cut:], (self._before + text[:cut])[-3:]
        return released

    def flush(self) -> str:
        """답이 끝났습니다. 붙잡은 꼬리를 글 끝으로 보고 걷습니다."""
        held, self._held = self._held, ""
        return _strip(held, len(held), self._before)


def _held_from(text: str) -> int:
    """표식이 될 수 있는 꼬리가 시작하는 자리입니다. 없으면 끝입니다."""
    start = max(0, len(text) - MAX_MARK_CHARS)
    return next(at for at in range(start, len(text) + 1) if _PARTIAL.fullmatch(text, at))


def _strip(text: str, cut: int, before: str) -> str:
    """`text[:cut]` 에서 표식을 걷습니다. 판정은 `cut` 너머와 이미 흘린 `before` 까지 봅니다."""
    kept, at = [], 0
    for mark in _MARK.finditer(text, 0, cut):
        if len(mark.group(0)) <= MAX_MARK_CHARS and not _is_noun(text, mark, before):
            kept.append(text[at : mark.start()])
            at = mark.end()
    kept.append(text[at:cut])
    return "".join(kept)


def _is_noun(text: str, mark: re.Match[str], before: str) -> bool:
    after = text[mark.end() : mark.end() + 2]
    if _NOUN_AFTER.match(after):
        return True
    preceding = (before + text[: mark.start()])[-3:]
    if not _ARROW_BEFORE.search(preceding):
        return False
    return bool(_BARE_ARROW_BEFORE.search(preceding)) or not _TEXT_AFTER.match(after)


def _labels(line: str) -> list[str]:
    return [
        label
        for mark in _MARK.finditer(line)
        if len(mark.group(0)) <= MAX_MARK_CHARS
        for label in _LABEL.findall(mark.group(0))
    ]
