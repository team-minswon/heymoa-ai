from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager

from heymoa.application.dto.credentials import ToolCredentials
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
        다시 부르면 이어 갑니다.

        **부르는 쪽이 중간에 닫을 수 있어야 합니다.** 닫히면 돌던 실행을 접습니다.

        `resume`이 있는 부름은 같은 턴의 이어 가기라 `TurnStarted`를 다시 내지 않습니다.
        실패는 예외가 아니라 `TurnFailed`입니다.
        """


class AgentRunner(ABC):
    @abstractmethod
    def session(
        self,
        turn: ChatTurn,
        credentials: ToolCredentials,
    ) -> AbstractAsyncContextManager[AgentSession]: ...
