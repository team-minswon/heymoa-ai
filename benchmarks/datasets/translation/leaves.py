"""케이스 JSON 에서 한글이 든 문자열만 골라 내고, 번역을 같은 자리에 다시 끼웁니다.

번역기는 이 문자열만 봅니다. 식별자·sequence·인용·종류 enum·키는 번역기에 가지 않으므로 바뀔 수 없습니다.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["Leaf", "has_hangul", "korean_leaves", "replace_leaves"]

_HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힣]")
_KEPT_KEYS = frozenset({"coverage"})
"""분류 꼬리표라 색인·집계와 묶여 있습니다. 한글이어도 번역하지 않습니다."""

type Path = tuple[str | int, ...]


@dataclass(frozen=True, slots=True)
class Leaf:
    path: Path
    text: str

    @property
    def field(self) -> str:
        """번역기에 보여 줄 자리 이름입니다. 번호는 빼고 키만 잇습니다(`events.must_mention`)."""
        return ".".join(str(part) for part in self.path if isinstance(part, str))


def has_hangul(text: str) -> bool:
    return bool(_HANGUL.search(text))


def korean_leaves(value: Any, path: Path = ()) -> list[Leaf]:
    if isinstance(value, dict):
        return [
            leaf
            for key, item in value.items()
            if key not in _KEPT_KEYS
            for leaf in korean_leaves(item, (*path, key))
        ]
    if isinstance(value, list):
        return [leaf for n, item in enumerate(value) for leaf in korean_leaves(item, (*path, n))]
    if isinstance(value, str) and has_hangul(value):
        return [Leaf(path, value)]
    return []


def replace_leaves(value: Any, translated: Mapping[Path, str], path: Path = ()) -> Any:
    """`value` 를 복사하며 번역한 자리만 바꿉니다. 나머지는 원본 값 그대로입니다."""
    if path in translated:
        return translated[path]
    if isinstance(value, dict):
        return {key: replace_leaves(item, translated, (*path, key)) for key, item in value.items()}
    if isinstance(value, list):
        return [replace_leaves(item, translated, (*path, n)) for n, item in enumerate(value)]
    return value
