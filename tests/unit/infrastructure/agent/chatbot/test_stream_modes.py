"""스트림 모드 이름은 상태 키와 무관합니다.

둘은 글자가 같을 뿐 다른 이름입니다. 겸용하면 상태 키를 바꾸는 순간 모드 이름이
같이 바뀌고, **답이 화면에 안 나오는데 턴은 성공으로 끝납니다.**
"""

from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
from langchain_core.messages import AIMessageChunk

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import TextDelta, TurnFailed
from heymoa.application.interfaces.context import ContextSource
from heymoa.domain.entities.chat import ChatKind, ChatScope, ChatTurn
from heymoa.infrastructure.agent import session as session_module
from heymoa.infrastructure.agent.session import NO_ANSWER, GraphSession
from heymoa.infrastructure.agent.stream.events import MODES, GraphEvents
from heymoa.infrastructure.agent.stream.roles import NodeRoles
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools import default_catalog

ANSWERS = "orchestrator"


class _NoSources(ContextSource):
    """이 테스트는 조회를 안 씁니다."""

    async def note(self, note_id: str) -> Any:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> Any:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")


class _Snapshot:
    interrupts: tuple[Any, ...] = ()

    def __init__(self, content: str) -> None:
        self.values = {"turn_content": content}


class _FakeGraph:
    """`astream`이 무엇을 받았는지만 기록합니다."""

    def __init__(self, content: str = "답") -> None:
        self.stream_mode: Any = None
        self._content = content

    def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self.stream_mode = kwargs["stream_mode"]
        content = self._content

        async def items() -> AsyncIterator[Any]:
            if content:
                yield ((), "messages", (AIMessageChunk(content=content), {"langgraph_node": ANSWERS}))

        return items()

    async def aget_state(self, config: Any) -> _Snapshot:
        return _Snapshot(self._content)


def _context() -> AgentContext:
    turn = ChatTurn(
        chat_id="chat-1",
        message="안녕",
        scope=ChatScope.NOTE,
        workspace_id="ws-1",
        chat_kind=ChatKind.SHARED,
        note_id="note-1",
    )
    return AgentContext(
        turn=turn,
        credentials=ToolCredentials({}),
        sources=_NoSources(),
        metrics=TurnMetrics(feature=CHAT, run_key=turn.chat_id),
    )


async def _run(graph: _FakeGraph) -> list[Any]:
    events = GraphEvents(
        default_catalog(), NodeRoles(answers=frozenset({ANSWERS})), lambda _: False
    )
    session = GraphSession(cast(Any, graph), _context(), events, max_steps=10, callbacks=[])
    return [event async for event in session.stream()]


async def test_모드_목록을_그대로_넘긴다() -> None:
    """목록으로 줘야 langgraph가 모드 이름을 같이 줍니다."""
    graph = _FakeGraph()

    await _run(graph)

    assert graph.stream_mode == ["messages", "updates"]


async def test_모드마다_다른_번역기가_붙는다() -> None:
    """`messages` 모드로 온 조각이 `TextDelta`가 됩니다."""
    found = await _run(_FakeGraph())

    assert TextDelta("답") in found


async def test_상태_키를_바꿔도_모드는_그대로다(monkeypatch: pytest.MonkeyPatch) -> None:
    """`MESSAGES`는 상태 채널 이름입니다. 모드 이름이 거기 묶이면 안 됩니다."""
    monkeypatch.setattr(session_module, "MESSAGES", "messages_v2")
    graph = _FakeGraph()

    await _run(graph)

    assert graph.stream_mode == ["messages", "updates"]


async def test_아무_문장도_안_나온_턴은_실패로_끝난다() -> None:
    """서술을 줄이면 한 글자도 안 낸 턴이 생길 수 있습니다. 그때 조용히 빈 답을 저장하지 않습니다."""
    found = await _run(_FakeGraph(content=""))

    assert str(cast(TurnFailed, found[-1]).cause) == NO_ANSWER


def test_모드는_둘이다() -> None:
    """번역기가 둘뿐이라 세 번째 모드는 조용히 `updates`로 갑니다."""
    assert MODES == ["messages", "updates"]
