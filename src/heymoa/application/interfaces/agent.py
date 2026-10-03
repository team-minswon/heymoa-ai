from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import TurnEvent
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision

__all__ = ["AgentRunner", "AgentSession"]


class AgentSession(ABC):
    @abstractmethod
    def stream(
        self,
        resume: ApprovalDecision | None = None,
    ) -> AsyncGenerator[TurnEvent, None]:
        """승인을 기다려야 하면 `ApprovalRequested`를 끝으로 멈춥니다. `resume`에 답을 담아
        **다른 요청이** 다시 부르면 이어 갑니다.

        **부르는 쪽이 중간에 닫을 수 있어야 합니다.** 닫히면 돌던 실행을 접습니다.

        `resume`이 있는 부름은 같은 턴의 이어 가기라 `TurnStarted`를 다시 내지 않습니다.
        실패는 예외가 아니라 `TurnFailed`입니다.
        """


class AgentRunner(ABC):
    @abstractmethod
    def session(
        self,
        turn: ChatTurn,
        credentials: ToolCredentialsDto,
    ) -> AbstractAsyncContextManager[AgentSession]: ...

    @abstractmethod
    async def pending_approval(self, turn: ChatTurn) -> str | None:
        """이 대화가 지금 멈춰 서서 기다리는 승인입니다. 없으면 `None`입니다.

        **재개 전에 반드시 봅니다.** 멈춰 있지 않은 자리에 답을 던지면 마지막으로 굳은
        지점부터 다시 실행됩니다 — 승인을 한 번도 안 받은 외부 쓰기가 그때 나갑니다.
        """
