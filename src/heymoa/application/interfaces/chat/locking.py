from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

__all__ = ["TurnLock"]


class TurnLock(ABC):
    @abstractmethod
    def hold(self, chat_id: str, turn_id: str) -> AbstractAsyncContextManager[None]:
        """같은 채팅의 앞 턴이 끝날 때까지 기다렸다가 차례를 잡습니다.

        차례를 잡은 동안 토큰을 비교해 기한을 갱신하고, 소유권을 잃으면 실행을 취소합니다.

        Args:
            turn_id: 로그에 남기는 열쇠입니다.

        Raises:
            DomainError: 기다림이 상한을 넘었습니다.
        """
