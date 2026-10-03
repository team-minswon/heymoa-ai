import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import ApprovalResolved, TurnEvent
from heymoa.application.interfaces.agent import AgentRunner
from heymoa.application.interfaces.locking import TurnLock
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import ApprovalResolutionVo

__all__ = ["ChatMessageService"]

logger = logging.getLogger(__name__)


class ChatMessageService:
    """사건 흐름 하나가 실행 한 조각입니다.

    승인이 뜨면 그 조각은 거기서 끝납니다. 답을 기다리며 붙잡고 있지 않습니다 —
    사람이 자리를 뜬 채로 도는 태스크가 우리 쪽 자원을 쥐고, 그 시간이 곧 상한이
    됩니다. 이어 가기는 승인 요청이 새 조각으로 엽니다.
    """

    def __init__(self, runner: AgentRunner, lock: TurnLock) -> None:
        self._runner = runner
        self._lock = lock

    async def resolve_approval(
        self,
        turn: ChatTurn,
        credentials: ToolCredentialsDto,
        resolution: ApprovalResolutionVo,
    ) -> AsyncGenerator[TurnEvent, None]:
        """멈춰 선 자리가 그 승인일 때만 이어 갑니다. 아니면 `ApprovalNotFoundError`입니다.

        태스크를 만들기 전에 판정합니다. `202` 뒤에는 404를 낼 방법이 없고,
        멈춰 있지 않은 자리에 답을 던지면 마지막으로 굳은 지점부터 다시 실행됩니다 —
        승인을 한 번도 안 받은 외부 쓰기가 그때 나갑니다.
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
            # 락 밖 대조를 둘 다 통과한 재개가 있습니다. 늦은 쪽은 앞 재개가 세운 다음
            # 카드에 이 결정을 넣게 되니, 락 안에서 다시 보고 다르면 아무것도 안 냅니다.
            if resume is not None and not await self._still_pending(turn, resume):
                return
            async with self._runner.session(turn, credentials) as agent:
                if resume is not None:
                    # server가 이 사건으로 승인 행을 확정합니다. 안 내면 사람이 누른 것이
                    # 어디에도 안 남고, 뒤따르는 도구 결과가 짝 없는 행이 됩니다.
                    yield ApprovalResolved(resume.approval_id, resume.decision)
                # `async for`만 쓰면 우리가 중간에 닫힐 때 이 스트림이 미아가 됩니다.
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
