"""승인이 뜨면 스트림이 거기서 끝나는가, 그리고 끊겨도 종료 이벤트가 나가는가.

예전에는 승인 요청 뒤에도 스트림이 살아서 답을 기다렸고, 이 파일은 「끊었을 때 그 대기가
치워지는가」를 봤습니다. **이제 기다리는 자리 자체가 없습니다.** 승인 카드가 마지막
프레임이고 재개는 다른 요청이 엽니다.

그래서 여기 남는 물음은 둘입니다 — 승인 뒤에 스트림이 실제로 닫히는가, 사건 하나 못 내고
터져도 계약대로 끝나는가.
"""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import pytest

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TurnEvent,
    TurnFinished,
    TurnStarted,
)
from heymoa.application.interfaces.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.locking import TurnLock
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalResolution,
)
from heymoa.presentation.sse import to_frames

CHAT_ID = "0HZX2K7M9Q4AE"
APPROVAL_ID = "0K9GVJT2C4Q7F"
OTHER_APPROVAL_ID = "0K9GVJT2C4Q8G"

KEEPALIVE_SECONDS = 15.0
"""배포와 같은 간격입니다. 이 파일은 keepalive 자체를 안 봅니다."""

TURN = ChatTurn(chat_id=CHAT_ID, message="이슈 만들어 줘", workspace_id="ws-1")


class _OpenLock(TurnLock):
    """직렬화는 이 테스트의 관심이 아닙니다."""

    @asynccontextmanager
    async def hold(self, chat_id: str) -> AsyncGenerator[None]:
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
            ApprovalRequest(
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
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        try:
            yield _StuckSession(self.resumed)
        finally:
            # 승인 프레임 뒤에 여기까지 와야 실행이 미아로 안 남습니다.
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
def stream(service: ChatMessageService) -> AsyncIterator[str]:
    return to_frames(service(TURN, ToolCredentials({})), KEEPALIVE_SECONDS)


async def test_승인_요청이_흘러온다(stream: AsyncIterator[str]) -> None:
    seen = [frame async for frame in stream]

    assert APPROVAL_ID in seen[-1]


async def test_승인_요청이_스트림의_마지막_프레임이다(stream: AsyncIterator[str]) -> None:
    """**여기가 이 파일의 요점입니다.** 붙잡고 있으면 사람이 자리를 뜬 시간이 그대로
    우리 쪽 자원 점유가 됩니다."""
    seen = [frame async for frame in stream]

    assert seen[-1].startswith("event: tool_approval_request\n")


async def test_승인_요청_뒤에_runner_세션이_닫힌다(
    stream: AsyncIterator[str], runner: _StuckRunner
) -> None:
    """스트림이 끝났는데 실행이 안 닫히면 그래프 실행이 미아가 됩니다."""
    async for _ in stream:
        pass

    assert runner.closed is True


async def test_재개는_승인_확정을_먼저_흘린다(service: ChatMessageService) -> None:
    """**server가 이 사건으로 승인 행을 확정합니다.** 빠지면 사람이 누른 것이 안 남습니다."""
    events = await service.resolve_approval(
        TURN, ToolCredentials({}), ApprovalResolution(APPROVAL_ID, ApprovalDecision.APPROVED)
    )

    seen = [frame async for frame in to_frames(events, KEEPALIVE_SECONDS)]

    assert seen[0].startswith("event: tool_approval_resolved\n")


async def test_재개가_결정을_실행으로_넘긴다(
    service: ChatMessageService, runner: _StuckRunner
) -> None:
    events = await service.resolve_approval(
        TURN, ToolCredentials({}), ApprovalResolution(APPROVAL_ID, ApprovalDecision.REJECTED)
    )
    async for _ in to_frames(events, KEEPALIVE_SECONDS):
        pass

    assert runner.resumed == [ApprovalDecision.REJECTED]


async def test_멈춰_선_자리가_다르면_재개를_거절한다() -> None:
    """**이 검사가 없으면 승인 없이 외부 쓰기가 한 번 더 나갑니다.** interrupt가 없는
    자리에 답을 던지면 마지막으로 굳은 지점부터 다시 실행되기 때문입니다."""
    runner = _StuckRunner(pending=OTHER_APPROVAL_ID)
    service = ChatMessageService(runner, _OpenLock())

    with pytest.raises(ApprovalNotFoundError):
        await service.resolve_approval(
            TURN, ToolCredentials({}), ApprovalResolution(APPROVAL_ID, ApprovalDecision.APPROVED)
        )


async def test_거절된_재개는_실행을_아예_안_건드린다() -> None:
    runner = _StuckRunner(pending=None)
    service = ChatMessageService(runner, _OpenLock())

    with pytest.raises(ApprovalNotFoundError):
        await service.resolve_approval(
            TURN, ToolCredentials({}), ApprovalResolution(APPROVAL_ID, ApprovalDecision.APPROVED)
        )

    assert runner.resumed == []


class _BrokenRunner(AgentRunner):
    """락이나 DB가 죽은 상황입니다. 사건 하나도 못 냅니다."""

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        raise RuntimeError("checkpoint DB가 죽었습니다")
        yield  # pragma: no cover — 위에서 끝납니다

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        return APPROVAL_ID


async def test_사건_밖에서_터져도_error로_끝낸다() -> None:
    """계약이 "종료 이벤트 없이 닫히면 위반"이라고 정한 자리입니다.

    헤더가 이미 나가서 상태 코드로는 못 알립니다. 여기가 비면 server가 스트림을 실패로
    처리하고 사용자는 이유를 못 봅니다.
    """
    service = ChatMessageService(_BrokenRunner(), _OpenLock())
    seen = [
        frame async for frame in to_frames(service(TURN, ToolCredentials({})), KEEPALIVE_SECONDS)
    ]

    assert seen[-1].startswith("event: error\n")


async def test_그_error에_계약의_코드가_실린다() -> None:
    service = ChatMessageService(_BrokenRunner(), _OpenLock())
    seen = [
        frame async for frame in to_frames(service(TURN, ToolCredentials({})), KEEPALIVE_SECONDS)
    ]

    assert '"code":"INTERNAL"' in seen[-1]
