from collections.abc import AsyncIterator
from typing import Protocol

from heymoa_ai.domain.entities.chat import ApprovalDecision, ChatTurn, ChatTurnEvent

__all__ = ["ApprovalRegistry", "ChatAgent"]


class ChatAgent(Protocol):
    """한 턴을 돌리고 사건을 흘립니다.

    **실패도 예외가 아니라 `TurnFailed`로 흘립니다.** 헤더가 이미 나간 뒤라
    호출자가 상태 코드를 바꿀 수 없기 때문입니다.
    """

    def stream(self, turn: ChatTurn) -> AsyncIterator[ChatTurnEvent]: ...


class ApprovalRegistry(Protocol):
    """쓰기 도구의 승인을 기다리고 깨웁니다.

    **두 HTTP 요청에 걸칩니다.** SSE를 붙들고 있는 요청이 `wait`하고,
    승인 요청이 `resolve`합니다 — 그래서 같은 프로세스 안에 있어야 합니다.
    """

    def register(self, chat_id: str, approval_id: str) -> None:
        """**승인 요청을 알리기 전에** 자리를 잡습니다. 안 그러면 먼저 온 승인이 404입니다."""
        ...

    async def wait(self, chat_id: str, approval_id: str) -> ApprovalDecision:
        """결정이 올 때까지 기다립니다. **타임아웃은 `REJECTED`입니다** — 오류가 아닙니다."""
        ...

    def resolve(self, chat_id: str, approval_id: str, decision: ApprovalDecision) -> bool:
        """대기 중이던 요청을 깨웁니다. 그런 짝이 없으면 `False`입니다."""
        ...
