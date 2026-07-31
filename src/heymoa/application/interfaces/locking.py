from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

__all__ = ["SingleFlight", "TurnLock"]


class SingleFlight(ABC):
    @abstractmethod
    def claim(self, key: str) -> AbstractAsyncContextManager[bool]:
        """못 잡으면 기다리지 않고 `False`입니다."""


class TurnLock(ABC):
    @abstractmethod
    def hold(self, chat_id: str) -> AbstractAsyncContextManager[None]:
        """앞의 턴이 끝날 때까지 기다립니다."""
