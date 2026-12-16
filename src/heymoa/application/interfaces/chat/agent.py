from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import TurnEvent
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.chat.approval import ApprovalDecision

__all__ = ["AgentRunner", "AgentSession"]


class AgentSession(ABC):
    @abstractmethod
    def stream(
        self,
        resume: ApprovalDecision | None = None,
    ) -> AsyncGenerator[TurnEvent, None]:
        """턴을 실행하며 이벤트를 냅니다.

        승인을 기다려야 하면 `ApprovalRequested` 를 끝으로 멈추고, 다른 요청이 `resume` 에 답을 담아 다시
        부르면 이어 갑니다. 부르는 쪽이 중간에 닫으면 돌던 실행을 접습니다. 실패는 예외가 아니라
        `TurnFailed` 로 냅니다.

        Args:
            resume: 승인 답입니다. 주면 같은 턴을 이어 가므로 `TurnStarted` 를 다시 내지 않습니다.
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
        """대화가 멈춰 서서 기다리는 승인을 돌려줍니다. 없으면 `None` 입니다.

        재개하기 전에 확인합니다. 멈추지 않은 자리에 답을 넣으면 마지막 체크포인트부터 다시 실행되어
        승인받지 않은 외부 쓰기가 나갑니다.
        """
