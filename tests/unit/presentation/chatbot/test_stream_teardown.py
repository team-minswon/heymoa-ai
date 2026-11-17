"""승인이 뜨면 사건 흐름이 거기서 끝나는가.

예전에는 승인 요청 뒤에도 스트림이 살아서 답을 기다렸고, 이 파일은 「끊었을 때 그 대기가
치워지는가」를 봤습니다. **이제 기다리는 자리 자체가 없습니다.** 승인 카드가 마지막
사건이고 재개는 다른 요청이 엽니다.

사건 밖의 실패(락·DB)가 `error` 프레임으로 닫히는지는 `test_turn_runs.py` 가 봅니다.
"""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import pytest

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    ApprovalResolved,
    TurnEvent,
    TurnFinished,
    TurnStarted,
)
from heymoa.application.interfaces.chat.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.chat.locking import TurnLock
from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.chat.approval import (
    ApprovalDecision,
    ApprovalRequestVo,
    ApprovalResolutionVo,
)

CHAT_ID = "0HZX2K7M9Q4AE"
APPROVAL_ID = "0K9GVJT2C4Q7F"
OTHER_APPROVAL_ID = "0K9GVJT2C4Q8G"

TURN = ChatTurn(chat_id=CHAT_ID, message="이슈 만들어 줘", workspace_id="ws-1")


class _OpenLock(TurnLock):
    """직렬화는 이 테스트의 관심이 아닙니다."""

    @asynccontextmanager
    async def hold(self, chat_id: str, turn_id: str) -> AsyncGenerator[None]:
        yield


class _StuckSession(AgentSession):
    """승인을 요구하고 멈춥니다. 재개되면 답을 냅니다."""

    def __init__(self, resumed: list[ApprovalDecision]) -> None:
        self._resumed = resumed

    async def stream(
        self, resume: ApprovalDecision | None = None
    ) -> AsyncGenerator[TurnEvent, None]:
        if resume is not None:
            self._resumed.append(resume)
            yield TurnFinished("m-1", "만들었습니다.")
            return
        yield TurnStarted(CHAT_ID, "m-1")
        yield ApprovalRequested(
            ApprovalRequestVo(
                approval_id=APPROVAL_ID, tool_call_id="call_01", tool="linear.create_issue"
            )
        )


class _StuckRunner(AgentRunner):
    def __init__(self, pending: str | None = APPROVAL_ID) -> None:
        self.closed = False
        self.resumed: list[ApprovalDecision] = []
        self._pending = pending

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentialsDto
    ) -> AsyncGenerator[AgentSession]:
        try:
            yield _StuckSession(self.resumed)
        finally:
            # 승인 사건 뒤에 여기까지 와야 실행이 미아로 안 남습니다.
            self.closed = True

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        return self._pending


@pytest.fixture
def runner() -> _StuckRunner:
    return _StuckRunner()


@pytest.fixture
def service(runner: _StuckRunner) -> ChatMessageService:
    return ChatMessageService(runner, _OpenLock())


@pytest.fixture
def stream(service: ChatMessageService) -> AsyncIterator[TurnEvent]:
    return service(TURN, ToolCredentialsDto({}))


async def test_승인_요청이_흘러온다(stream: AsyncIterator[TurnEvent]) -> None:
    seen = [event async for event in stream]

    assert isinstance(seen[-1], ApprovalRequested) and seen[-1].request.approval_id == APPROVAL_ID


async def test_승인_요청이_마지막_사건이다(stream: AsyncIterator[TurnEvent]) -> None:
    """**여기가 이 파일의 요점입니다.** 붙잡고 있으면 사람이 자리를 뜬 시간이 그대로
    우리 쪽 자원 점유가 됩니다."""
    seen = [type(event) for event in [e async for e in stream]]

    assert seen == [TurnStarted, ApprovalRequested]


async def test_승인_요청_뒤에_runner_세션이_닫힌다(
    stream: AsyncIterator[TurnEvent], runner: _StuckRunner
) -> None:
    """사건이 끝났는데 실행이 안 닫히면 그래프 실행이 미아가 됩니다."""
    async for _ in stream:
        pass

    assert runner.closed is True


async def test_재개는_승인_확정을_먼저_흘린다(service: ChatMessageService) -> None:
    """**server가 이 사건으로 승인 행을 확정합니다.** 빠지면 사람이 누른 것이 안 남습니다."""
    events = await service.resolve_approval(
        TURN, ToolCredentialsDto({}), ApprovalResolutionVo(APPROVAL_ID, ApprovalDecision.APPROVED)
    )

    seen = [event async for event in events]

    assert isinstance(seen[0], ApprovalResolved)


async def test_재개가_결정을_실행으로_넘긴다(
    service: ChatMessageService, runner: _StuckRunner
) -> None:
    events = await service.resolve_approval(
        TURN, ToolCredentialsDto({}), ApprovalResolutionVo(APPROVAL_ID, ApprovalDecision.REJECTED)
    )
    async for _ in events:
        pass

    assert runner.resumed == [ApprovalDecision.REJECTED]


async def test_멈춰_선_자리가_다르면_재개를_거절한다() -> None:
    """**이 검사가 없으면 승인 없이 외부 쓰기가 한 번 더 나갑니다.** interrupt가 없는
    자리에 답을 던지면 마지막으로 굳은 지점부터 다시 실행되기 때문입니다."""
    runner = _StuckRunner(pending=OTHER_APPROVAL_ID)
    service = ChatMessageService(runner, _OpenLock())

    with pytest.raises(ApprovalNotFoundError):
        await service.resolve_approval(
            TURN,
            ToolCredentialsDto({}),
            ApprovalResolutionVo(APPROVAL_ID, ApprovalDecision.APPROVED),
        )


async def test_거절된_재개는_실행을_아예_안_건드린다() -> None:
    runner = _StuckRunner(pending=None)
    service = ChatMessageService(runner, _OpenLock())

    with pytest.raises(ApprovalNotFoundError):
        await service.resolve_approval(
            TURN,
            ToolCredentialsDto({}),
            ApprovalResolutionVo(APPROVAL_ID, ApprovalDecision.APPROVED),
        )

    assert runner.resumed == []
