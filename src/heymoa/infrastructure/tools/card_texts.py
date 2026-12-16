"""카드를 만드는 동안만 카탈로그의 언어 문구를 사용합니다."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType

__all__ = ["card_language", "card_text"]

_PHRASES: ContextVar[Mapping[str, str]] = ContextVar("card_phrases", default=MappingProxyType({}))


@contextmanager
def card_language(phrases: Mapping[str, str]) -> Iterator[None]:
    token = _PHRASES.set(phrases)
    try:
        yield
    finally:
        _PHRASES.reset(token)


def card_text(key: str, korean: str) -> str:
    return _PHRASES.get().get(key, korean)
