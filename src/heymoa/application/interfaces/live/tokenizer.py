from abc import ABC, abstractmethod

__all__ = ["TokenCodec"]


class TokenCodec(ABC):
    @property
    @abstractmethod
    def version(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def size_of(self, text: str) -> int:
        raise NotImplementedError

    @abstractmethod
    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        """code point 경계에서 `limit` 안에 드는 가장 긴 suffix 와 그 시작 offset 을 돌려줍니다."""
