from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

__all__ = ["SingleFlight", "TurnLock"]


class SingleFlight(ABC):
    @abstractmethod
    def claim(self, key: str) -> AbstractAsyncContextManager[bool]:
        """못 잡으면 기다리지 않고 `False`입니다."""


class TurnLock(ABC):
    @abstractmethod
    def hold(self, chat_id: str, turn_id: str) -> AbstractAsyncContextManager[None]:
        """같은 채팅의 앞 턴이 끝날 때까지 기다립니다. `turn_id` 는 로그에 남기는 열쇠입니다.

        기다림에 상한이 있고, 넘으면 `DomainError` 입니다. 잡은 차례에는 늘리지 않는 기한이 있어,
        턴 실행(`TurnRuns`)이 기한보다 짧은 턴 상한으로 그 턴을 끊습니다.
        """
