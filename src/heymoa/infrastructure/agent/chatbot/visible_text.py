"""모델이 돌려준 내용에서 사용자에게 보일 텍스트만 뽑습니다."""

from collections.abc import Mapping
from typing import Any

__all__ = ["ROUND_BREAK", "holds_as_plan", "round_break", "to_visible_text"]

ROUND_BREAK = "\n"
"""왕복 사이에 끼우는 줄바꿈입니다."""


def to_visible_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(_block(part) for part in content)


def _block(part: Any) -> str:
    if isinstance(part, str):
        return part
    if isinstance(part, Mapping) and part.get("type") == "text":
        text = part.get("text")
        return text if isinstance(text, str) else ""
    return ""


def round_break(before: str, after: str) -> str:
    """앞 왕복의 답과 이번 왕복의 답 사이에 끼울 글을 돌려줍니다. 둘 다 있고 맞닿는 쪽이 공백이 아닐 때만 줄을 바꿉니다."""
    if before and after and not before[-1].isspace() and not after[0].isspace():
        return ROUND_BREAK
    return ""


def holds_as_plan(text: str, hold_chars: int) -> bool:
    """응답 앞머리를 계획 문장으로 붙잡아 둘 수 있는 길이인지 봅니다."""
    return len(text) <= hold_chars
