from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

__all__ = ["TurnLock"]


class TurnLock(ABC):
    @abstractmethod
    def hold(self, chat_id: str, turn_id: str) -> AbstractAsyncContextManager[None]:
        """같은 채팅의 앞 턴이 끝날 때까지 기다립니다. `turn_id` 는 로그에 남기는 열쇠입니다.

        기다림에 상한이 있고, 넘으면 `DomainError` 입니다. 잡은 차례에는 토큰을 비교해 기한을 갱신하고, 소유권을 잃으면 실행을 취소합니다.
        턴 실행(`TurnRunService`)의 전체 상한은 임대 갱신과 독립입니다.
        """
