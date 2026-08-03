"""모델이 돌려준 내용에서 사용자에게 보일 텍스트만 뽑습니다.

`content`는 문자열일 때도 있고 블록 목록일 때도 있습니다. 목록에는 추론이나 도구
호출 블록이 섞여 있어서, 통째로 이어 붙이면 화면에 안 보여야 할 것이 나갑니다.
"""

from collections.abc import Mapping
from typing import Any

__all__ = ["text_of"]


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(_block(part) for part in content)


def _block(part: Any) -> str:
    if isinstance(part, str):
        return part
    if isinstance(part, Mapping) and part.get("type") == "text":
        return str(part.get("text", ""))
    return ""
