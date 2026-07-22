from collections.abc import AsyncIterator
from typing import Protocol

from heymoa_ai.domain.entities.chat import ChatTurn, ChatTurnEvent

__all__ = ["ChatAgent"]


class ChatAgent(Protocol):
    """한 턴을 돌리고 사건을 흘립니다.

    **실패도 예외가 아니라 `TurnFailed`로 흘립니다.** 헤더가 이미 나간 뒤라
    호출자가 상태 코드를 바꿀 수 없기 때문입니다.
    """

    def stream(self, turn: ChatTurn) -> AsyncIterator[ChatTurnEvent]: ...
