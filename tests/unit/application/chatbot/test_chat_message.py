"""`ChatMessageService` — 승인 재개가 락을 잡은 뒤에도 같은 카드를 가리키는가."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import ApprovalRequested, TurnEvent
from heymoa.application.interfaces.chat.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.chat.locking import TurnLock
from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.chat.approval import (
    ApprovalDecision,
    ApprovalRequestVo,
    ApprovalResolutionVo,
)

TURN = ChatTurn(chat_id="chat-1", message="이슈 만들어 줘", workspace_id="ws-1")
CREDENTIALS = ToolCredentialsDto({})


class _Lock(TurnLock):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def hold(self, chat_id: str, turn_id: str) -> AsyncIterator[None]:
        async with self._lock:
            yield


class _Runner(AgentRunner):
    """재개 한 번에 도구를 한 번 실행하고 다음 카드에서 멈춥니다."""

    def __init__(self) -> None:
        self.pending: str | None = "a1"
        self.executed = 0

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        return self.pending

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentialsDto
    ) -> AsyncIterator[AgentSession]:
        yield _Session(self)


class _Session(AgentSession):
    def __init__(self, runner: _Runner) -> None:
        self._runner = runner

    async def stream(
        self, resume: ApprovalDecision | None = None
    ) -> AsyncGenerator[TurnEvent, None]:
        await asyncio.sleep(0)
        self._runner.executed += 1
        self._runner.pending = "a2"
        yield ApprovalRequested(ApprovalRequestVo("a2", "call-2", "create_issue"))


async def _drain(events: AsyncGenerator[TurnEvent, None]) -> list[TurnEvent]:
    return [event async for event in events]


async def test_같은_승인으로_겹친_재개_둘은_도구를_한_번만_실행한다() -> None:
    runner = _Runner()
    service = ChatMessageService(runner, _Lock())
    approved = ApprovalResolutionVo("a1", ApprovalDecision.APPROVED)

    first = await service.resolve_approval(TURN, CREDENTIALS, approved)
    second = await service.resolve_approval(TURN, CREDENTIALS, approved)
    await asyncio.gather(_drain(first), _drain(second))

    assert runner.executed == 1


async def test_락_뒤에서_카드가_바뀐_재개는_사건을_하나도_안_낸다() -> None:
    """턴은 먼저 들어간 재개가 끝냅니다. 늦은 쪽이 프레임을 쓰면 끝난 턴을 흔듭니다."""
    runner = _Runner()
    service = ChatMessageService(runner, _Lock())
    approved = ApprovalResolutionVo("a1", ApprovalDecision.APPROVED)

    first = await service.resolve_approval(TURN, CREDENTIALS, approved)
    second = await service.resolve_approval(TURN, CREDENTIALS, approved)
    await _drain(first)

    assert await _drain(second) == []
