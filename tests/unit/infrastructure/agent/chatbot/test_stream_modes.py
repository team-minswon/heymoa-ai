"""스트림 모드 이름은 상태 키와 무관합니다.

둘은 글자가 같을 뿐 다른 이름입니다. 겸용하면 상태 키를 바꾸는 순간 모드 이름이
같이 바뀌고, **답이 화면에 안 나오는데 턴은 성공으로 끝납니다.**
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.notes import NoteProposalsDto, NoteSummaryDto, SpokenLineDto
from heymoa.application.dto.turn_events import TextDelta, TurnFailed
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.infrastructure.agent.chatbot import session as session_module
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES
from heymoa.infrastructure.agent.chatbot.session import NO_ANSWER, GraphSession
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING

ANSWERS = "orchestrator"


class _NoSources(ContextSource):
    """이 테스트는 조회를 안 씁니다."""

    async def note(self, note_id: str) -> Any:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> Any:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        raise AssertionError("이 테스트는 요약을 읽지 않습니다")

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        raise AssertionError("이 테스트는 화자 현황을 읽지 않습니다")

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("이 테스트는 최근 발언을 읽지 않습니다")


class _Interrupt:
    """승인으로 멈춘 자리입니다. 값의 모양만 맞춥니다."""

    value = {"approval_id": "ap-1", "tool_call_id": "c1", "tool": "linear_create_issue"}


class _Snapshot:
    def __init__(self, content: str, interrupts: tuple[Any, ...] = ()) -> None:
        self.values = {"turn_content": content}
        self.interrupts = interrupts
        self.tasks: tuple[Any, ...] = ()


class _FakeGraph:
    """`astream`이 무엇을 받았는지만 기록합니다."""

    def __init__(
        self,
        content: str = "답",
        usage: Any = None,
        approvals: int = 0,
        calls: list[tuple[str, dict[str, Any]]] | None = None,
    ) -> None:
        self.stream_mode: Any = None
        self._content = content
        self._usage = usage
        self._approvals = approvals
        self._calls = calls or []

    def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self.stream_mode = kwargs["stream_mode"]
        content = self._content
        usage = self._usage
        calls = self._calls
        metrics = kwargs["context"].metrics

        async def items() -> AsyncIterator[Any]:
            # 모델 노드가 하는 일입니다. 조각마다 한 번씩 지나갑니다.
            metrics.record_usage(usage)
            if content:
                yield (
                    (),
                    "messages",
                    (AIMessageChunk(content=content), {"langgraph_node": ANSWERS}),
                )
                yield ((), "updates", {ANSWERS: {MESSAGES: [AIMessage(content)]}})
            for index, (name, args) in enumerate(calls):
                asked = AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c{index}"}])
                yield ((), "updates", {ANSWERS: {MESSAGES: [asked]}})

        return items()

    async def aget_state(self, config: Any, subgraphs: bool = False) -> _Snapshot:
        if self._approvals:
            self._approvals -= 1
            return _Snapshot(self._content, (_Interrupt(),))
        return _Snapshot(self._content)


def _context() -> AgentContext:
    turn = ChatTurn(
        chat_id="chat-1",
        message="안녕",
        workspace_id="ws-1",
        note_ids=("note-1",),
    )
    return AgentContext(
        turn=turn,
        credentials=ToolCredentialsDto({}),
        sources=_NoSources(),
        metrics=TurnMetrics(feature=CHAT, run_key=turn.chat_id),
        reads=turn_reads(),
    )


def _session(graph: _FakeGraph, context: AgentContext) -> GraphSession:
    events = GraphEvents(
        default_catalog(RENDERING),
        lambda _: False,
        context.references,
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
    )
    return GraphSession(cast(Any, graph), context, events, max_steps=10)


async def _run(graph: _FakeGraph) -> list[Any]:
    session = _session(graph, _context())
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


async def test_공백만_남은_턴도_실패로_끝난다() -> None:
    """줄바꿈 한 글자는 화면에 아무것도 안 띄웁니다. 답이 아닌데 답으로 저장됩니다.

    서술을 줄이면 provider가 문장 대신 빈 줄만 내는 경우가 늘어납니다.
    """
    found = await _run(_FakeGraph(content="\n  "))

    assert str(cast(TurnFailed, found[-1]).cause) == NO_ANSWER


class _SilentGraph(_FakeGraph):
    """상태에는 답이 굳었는데 화면에는 한 글자도 흘리지 않은 턴입니다."""

    def __init__(self) -> None:
        super().__init__(content="")

    async def aget_state(self, config: Any, subgraphs: bool = False) -> _Snapshot:
        return _Snapshot("답")


async def test_흘린_답이_없으면_상태에_답이_있어도_실패로_끝난다() -> None:
    """저장되는 답은 흘린 토큰을 이은 것이어야 합니다. 화면에 없던 답을 저장하면 새로고침 뒤에만 답이 보입니다."""
    found = await _run(_SilentGraph())

    assert str(cast(TurnFailed, found[-1]).cause) == NO_ANSWER


async def test_승인으로_조각나도_출력_토큰이_한_값으로_쌓인다() -> None:
    """사용자가 기다린 한 턴이 지표 두 줄로 갈리면 중앙값이 절반으로 읽힙니다."""
    context = _context()
    session = _session(_FakeGraph(usage={"output_tokens": 30}, approvals=1), context)

    async for _ in session.stream():
        pass
    async for _ in session.stream(resume=ApprovalDecision.APPROVED):
        pass

    assert context.metrics.output_tokens == 60


async def test_승인을_기다린_시간이_턴에_쌓인다() -> None:
    """사람이 버튼을 누르기까지가 지금 총 소요에 통째로 섞여 있습니다.

    실측에서 536초 턴의 300초가 이것이었습니다. 떼어 놓지 않으면 왕복을 줄여 얻은
    초를 잴 수가 없습니다.
    """
    context = _context()
    session = _session(_FakeGraph(approvals=1), context)

    async for _ in session.stream():
        pass
    await asyncio.sleep(0.02)
    async for _ in session.stream(resume=ApprovalDecision.APPROVED):
        pass

    assert context.metrics.approval_wait >= 0.019


async def test_승인이_없던_턴은_대기가_안_쌓인다() -> None:
    context = _context()
    session = _session(_FakeGraph(), context)

    async for _ in session.stream():
        pass

    assert context.metrics.approval_wait == 0.0


async def _marks(*calls: tuple[str, dict[str, Any]]) -> list[str]:
    """세션을 한 번 돌리고 계측에 쌓인 도구 지문을 냅니다."""
    context = _context()
    session = _session(_FakeGraph(calls=list(calls)), context)

    async for _ in session.stream():
        pass
    return context.metrics.tool_marks


async def test_같은_인자로_두_번_부른_것은_한_지문으로_쌓인다() -> None:
    """세션이 반복 판정의 유일한 입력입니다. 여기서 안 세면 `tool_repeats`가 늘 0입니다."""
    marks = await _marks(
        ("linear_list_teams", {"query": "회의"}), ("linear_list_teams", {"query": "회의"})
    )

    assert len(set(marks)) == 1


async def test_인자가_다르면_다른_지문으로_쌓인다() -> None:
    """인자를 안 넘기면 둘 다 이름만 남아서, 다른 조회가 반복으로 세집니다."""
    marks = await _marks(
        ("linear_list_teams", {"query": "회의"}), ("linear_list_teams", {"query": "일정"})
    )

    assert len(set(marks)) == 2


async def test_부른_순서대로_계약_이름이_쌓인다() -> None:
    """`tool_seq`가 모델이 보는 이름과 계약 이름 사이에서 흔들리면 로그를 못 읽습니다."""
    context = _context()
    session = _session(_FakeGraph(calls=[("linear_list_teams", {})]), context)

    async for _ in session.stream():
        pass

    assert context.metrics.tool_names == ["linear.list_teams"]
