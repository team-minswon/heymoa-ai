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
        """Code point 경계에서 limit에 들어오는 가장 긴 suffix와 시작 offset을 반환합니다."""
