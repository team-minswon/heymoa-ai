"""소비자가 끊으면 승인 자리가 사라지는가.

**셋이 한 사슬입니다.** SSE가 소스를 닫고, 서비스가 runner 스트림을 닫고, 승인 세션이
자기가 잡은 자리를 치웁니다. 하나만 빠져도 나머지가 무의미해서 사슬 전체로 씁니다.

빠지면 스트림이 끝난 뒤 도착한 승인이 도구를 실행합니다. 그 실행은 아무 이력에도 안 남고
외부만 바뀝니다. 계약이 "그 창은 존재하지 않는다"고 못 박은 것이 이것입니다.
"""

import asyncio
import contextlib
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
from heymoa.application.services.approval import ApprovalService
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.domain.entities.chat import ChatScope, ChatTurn
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest
from heymoa.infrastructure.approvals import InMemoryApprovalGate
from heymoa.presentation.sse import frames

CHAT_ID = "0HZX2K7M9Q4AE"
APPROVAL_ID = "0K9GVJT2C4Q7F"
APPROVAL_TIMEOUT = 30.0

TURN = ChatTurn(
    chat_id=CHAT_ID, message="이슈 만들어 줘", scope=ChatScope.WORKSPACE, workspace_id="ws-1"
)


class _OpenLock(TurnLock):
    """직렬화는 이 테스트의 관심이 아닙니다."""

    @asynccontextmanager
    async def hold(self, chat_id: str) -> AsyncGenerator[None]:
        yield


class _StuckSession(AgentSession):
    """승인을 요구하고 멈춥니다. 재개되면 답을 냅니다."""

    async def stream(
        self, resume: ApprovalDecision | None = None
    ) -> AsyncGenerator[TurnEvent, None]:
        if resume is not None:
            yield TurnFinished("m-1", "만들었습니다.")
            return
        yield TurnStarted(CHAT_ID, "m-1")
        yield ApprovalRequested(
            ApprovalRequest(
                approval_id=APPROVAL_ID, tool_call_id="call_01", tool="linear.create_issue"
            )
        )


class _StuckRunner(AgentRunner):
    def __init__(self) -> None:
        self.closed = False

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        try:
            yield _StuckSession()
        finally:
            # 소비자가 끊었을 때 여기까지 와야 사슬이 이어진 것입니다.
            self.closed = True


@pytest.fixture
def gate() -> InMemoryApprovalGate:
    return InMemoryApprovalGate()


@pytest.fixture
def runner() -> _StuckRunner:
    return _StuckRunner()


@pytest.fixture
def stream(gate: InMemoryApprovalGate, runner: _StuckRunner) -> AsyncIterator[str]:
    service = ChatMessageService(runner, gate, _OpenLock(), APPROVAL_TIMEOUT)
    return frames(service(TURN, ToolCredentials({})))


async def _drain_to_approval(stream: AsyncIterator[str]) -> list[str]:
    """승인 요청 프레임까지 받습니다."""
    seen = []
    async for frame in stream:
        seen.append(frame)
        if "tool_approval_request" in frame:
            return seen
    raise AssertionError("승인 요청이 안 나왔습니다")


async def _cut(stream: AsyncIterator[str]) -> None:
    """클라이언트 절단을 흉내 냅니다.

    ASGI 서버가 하는 것과 같은 순서입니다. 대기 중인 `__anext__`를 취소하고 그다음
    제너레이터를 닫습니다. 순서를 바꾸면 "이미 돌고 있다"로 터집니다.
    """
    pending = asyncio.ensure_future(anext(stream))
    # 서비스가 승인 대기에 들어갈 틈을 줍니다. 안 주면 아직 등록도 안 된 상태입니다.
    await asyncio.sleep(0.05)
    pending.cancel()
    with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
        await pending
    if isinstance(stream, AsyncGenerator):
        await stream.aclose()


async def test_승인_요청이_흘러온다(stream: AsyncIterator[str]) -> None:
    frames_seen = await _drain_to_approval(stream)

    assert APPROVAL_ID in frames_seen[-1]


async def test_끊기_전에는_승인이_풀린다(
    stream: AsyncIterator[str], gate: InMemoryApprovalGate
) -> None:
    """사슬 테스트의 대조군입니다. 이게 실패하면 아래 404는 아무것도 증명하지 못합니다."""
    await _drain_to_approval(stream)
    pending = asyncio.ensure_future(anext(stream))
    await asyncio.sleep(0.05)

    assert await gate.resolve(CHAT_ID, APPROVAL_ID, ApprovalDecision.APPROVED) is True

    pending.cancel()
    with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
        await pending


async def test_소비자가_끊으면_승인이_404다(
    stream: AsyncIterator[str], gate: InMemoryApprovalGate
) -> None:
    """사슬의 끝입니다. 여기가 통과해야 "스트림 뒤에 도구만 실행되는 창"이 없습니다."""
    await _drain_to_approval(stream)
    await _cut(stream)

    with pytest.raises(ApprovalNotFoundError):
        await ApprovalService(gate)(CHAT_ID, APPROVAL_ID, ApprovalDecision.APPROVED)


async def test_소비자가_끊으면_runner_세션도_닫힌다(
    stream: AsyncIterator[str], runner: _StuckRunner
) -> None:
    """사슬의 가운데입니다. 서비스가 안 닫으면 그래프 실행이 미아가 됩니다."""
    await _drain_to_approval(stream)
    await _cut(stream)

    assert runner.closed is True


class _BrokenRunner(AgentRunner):
    """락이나 DB가 죽은 상황입니다. 사건 하나도 못 냅니다."""

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        raise RuntimeError("checkpoint DB가 죽었습니다")
        yield  # pragma: no cover — 위에서 끝납니다


async def test_사건_밖에서_터져도_error로_끝낸다() -> None:
    """계약이 "종료 이벤트 없이 닫히면 위반"이라고 정한 자리입니다.

    헤더가 이미 나가서 상태 코드로는 못 알립니다. 여기가 비면 server가 스트림을 실패로
    처리하고 사용자는 이유를 못 봅니다.
    """
    service = ChatMessageService(_BrokenRunner(), InMemoryApprovalGate(), _OpenLock(), 30.0)
    seen = [frame async for frame in frames(service(TURN, ToolCredentials({})))]

    assert seen[-1].startswith("event: error\n")


async def test_그_error에_계약의_코드가_실린다() -> None:
    service = ChatMessageService(_BrokenRunner(), InMemoryApprovalGate(), _OpenLock(), 30.0)
    seen = [frame async for frame in frames(service(TURN, ToolCredentials({})))]

    assert '"code":"INTERNAL"' in seen[-1]
