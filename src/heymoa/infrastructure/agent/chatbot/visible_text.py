"""모델이 돌려준 내용에서 사용자에게 보일 텍스트만 뽑습니다.

모델이 블록 목록으로 답할 때는 추론과 도구 호출이 같이 옵니다. 통째로 이어 붙이면
화면에 안 보여야 할 것이 나갑니다.
"""

from collections.abc import Mapping
from typing import Any

__all__ = ["ROUND_BREAK", "round_break", "to_visible_text"]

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
        # 자리만 잡아 둔 블록은 `text`가 비어 있습니다. 문자열로 찍으면 "None"이 화면에 나갑니다.
        return text if isinstance(text, str) else ""
    return ""


def round_break(before: str, after: str) -> str:
    """앞 왕복의 답과 이번 왕복의 답 사이에 끼울 글입니다. 둘 다 있고 맞닿는 쪽이 공백이 아닐 때만 줄을 바꿉니다.

    스트림과 턴 본문이 같은 자리에서 이것을 불러야 토큰을 이은 결과가 `message_end.content` 와 같습니다.
    """
    if before and after and not before[-1].isspace() and not after[0].isspace():
        return ROUND_BREAK
    return ""
