import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import ApprovalRequested, ApprovalResolved, TurnEvent
from heymoa.application.interfaces.agent import AgentRunner
from heymoa.application.interfaces.approval import ApprovalGate, ApprovalSession
from heymoa.application.interfaces.locking import TurnLock
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest

__all__ = ["ChatMessageService"]


class ChatMessageService:
    def __init__(
        self,
        runner: AgentRunner,
        gate: ApprovalGate,
        lock: TurnLock,
        approval_timeout: float,
    ) -> None:
        self._runner = runner
        self._gate = gate
        self._lock = lock
        self._approval_timeout = approval_timeout

    async def __call__(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncIterator[TurnEvent]:
        async with (
            self._lock.hold(turn.chat_id),
            self._gate.session(turn.chat_id) as approvals,
            self._runner.session(turn, credentials) as agent,
        ):
            resume: ApprovalDecision | None = None
            while True:
                pending: ApprovalRequest | None = None
                # `async for`만 쓰면 우리가 중간에 닫힐 때 이 스트림이 미아가 됩니다.
                async with aclosing(agent.stream(resume)) as events:
                    async for event in events:
                        if isinstance(event, ApprovalRequested):
                            await approvals.expect(event.request.approval_id)
                            pending = event.request
                        yield event
                if pending is None:
                    return
                resume = await self._decide(approvals, pending.approval_id)
                yield ApprovalResolved(pending.approval_id, resume)

    async def _decide(self, approvals: ApprovalSession, approval_id: str) -> ApprovalDecision:
        """기다리다 시간이 지나면 거절입니다. 오류가 아닙니다."""
        try:
            async with asyncio.timeout(self._approval_timeout):
                return await approvals.wait(approval_id)
        except TimeoutError:
            return ApprovalDecision.REJECTED
