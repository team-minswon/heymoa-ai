import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import ApprovalResolved, TurnEvent
from heymoa.application.interfaces.chat.agent import AgentRunner
from heymoa.application.interfaces.chat.locking import TurnLock
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.chat.approval import ApprovalResolutionVo

__all__ = ["ChatMessageService"]

logger = logging.getLogger(__name__)


class ChatMessageService:
    """채팅 흐름 하나를 실행 한 조각씩 돌립니다. 승인이 뜨면 그 조각은 거기서 끝납니다."""

    def __init__(self, runner: AgentRunner, lock: TurnLock) -> None:
        self._runner = runner
        self._lock = lock

    async def resolve_approval(
        self,
        turn: ChatTurn,
        credentials: ToolCredentialsDto,
        resolution: ApprovalResolutionVo,
    ) -> AsyncGenerator[TurnEvent, None]:
        """멈춘 자리가 그 승인일 때만 실행을 이어 갑니다.

        Raises:
            ApprovalNotFoundError: 멈춘 자리가 그 승인이 아닐 때 올립니다.
        """
        if await self._runner.pending_approval(turn) != resolution.approval_id:
            raise ApprovalNotFoundError(resolution.approval_id)
        return self(turn, credentials, resolution)

    async def __call__(
        self,
        turn: ChatTurn,
        credentials: ToolCredentialsDto,
        resume: ApprovalResolutionVo | None = None,
    ) -> AsyncGenerator[TurnEvent, None]:
        async with self._lock.hold(turn.chat_id, turn.turn_id):
            if resume is not None and not await self._still_pending(turn, resume):
                return
            async with self._runner.session(turn, credentials) as agent:
                if resume is not None:
                    yield ApprovalResolved(resume.approval_id, resume.decision)
                decision = resume.decision if resume else None
                async with aclosing(agent.stream(decision)) as events:
                    async for event in events:
                        yield event

    async def _still_pending(self, turn: ChatTurn, resume: ApprovalResolutionVo) -> bool:
        pending = await self._runner.pending_approval(turn)
        if pending == resume.approval_id:
            return True
        logger.info(
            "락을 잡는 사이 카드가 바뀌어 재개를 접습니다: chat_id=%s approval_id=%s pending=%s",
            turn.chat_id,
            resume.approval_id,
            pending,
        )
        return False
