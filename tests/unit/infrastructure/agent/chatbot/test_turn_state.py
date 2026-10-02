"""승인을 건너 살아남아야 하는 둘 — 근거와 대기 시작 시각 — 이 프로세스가 아니라 checkpoint 에 있는가.

두 대에서 돌면 1차와 재개가 다른 프로세스일 수 있습니다. 프로세스 캐시에 두면 그 사이에
사라집니다.
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.errors import GraphRecursionError
from langgraph.runtime import Runtime

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.notes import NoteProposals, SpokenLine
from heymoa.application.dto.turn_events import TextDelta, ThinkingDelta, TurnFinished
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.policies.chat import (
    HistoryLimits,
    OrchestratorSpec,
    ProfileSpec,
    ResolvedProfile,
    TurnLimits,
)
from heymoa.application.policies.nodes import Effort
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.model import build_model_node
from heymoa.infrastructure.agent.chatbot.providers.nodes.approval import ASKED_AT
from heymoa.infrastructure.agent.chatbot.session import GraphSession
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, READ_NOTES, TURN_CONTENT
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.template import Sections
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools import default_catalog
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING

PROMPT = "chat/scoped"  # 탐색 agent 가 없는 profile 이라 직결용 지시문입니다
ANSWERS = "orchestrator"


class _Answering:
    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return AIMessage("답입니다")


class _Reading(Retriever):
    """범위 노트 하나를 근거에 올립니다. 리트리버가 하는 일 그대로입니다."""

    async def build_sections(self, context: AgentContext) -> Sections:
        context.read_notes["n-scoped"] = "범위 회의"
        return {"scope": "범위"}

    def excluded_note(self, turn: ChatTurn) -> str | None:
        return None


class _NoSources(ContextSource):
    async def note(self, note_id: str) -> Any:
        raise AssertionError("조회를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> Any:
        raise AssertionError("조회를 안 씁니다")

    async def read_proposals(self, note_id: str) -> NoteProposals:
        raise AssertionError("조회를 안 씁니다")

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLine, ...]:
        raise AssertionError("조회를 안 씁니다")


def _profile() -> ResolvedProfile:
    spec = ProfileSpec(
        orchestrator=OrchestratorSpec(
            model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt=PROMPT
        ),
        providers=(),
    )
    return ResolvedProfile(
        key="chat",
        spec=spec,
        providers={},
        limits=TurnLimits(
            orchestrator_steps=50,
            max_concurrent_reads=6,
            history=HistoryLimits(intact_turns=1, max_chars=1000),
            rendering=RENDERING,
        ),
    )


def _context() -> AgentContext:
    return AgentContext(
        turn=ChatTurn(chat_id="c1", message="질문", workspace_id="w1"),
        credentials=ToolCredentials(values={}),
        sources=_NoSources(),
        metrics=TurnMetrics(feature=CHAT, run_key="c1"),
        reads=turn_reads(),
    )


async def _model_node(state: dict[str, Any], context: AgentContext) -> dict[str, Any]:
    profile = _profile()
    node = build_model_node(
        profile,
        _Answering(),  # type: ignore[arg-type]
        StaticPrompts({PROMPT: "지시"}),
        Binding(profile, []),
        _Reading(),
        profile.limits.history,
    )
    result: dict[str, Any] = await node(state, Runtime(context=context))
    return result


async def test_모델_노드가_state_의_근거에_이번_실행의_근거를_합쳐_돌려준다() -> None:
    """1차(state)에서 도구로 연 것과 재개(context)에서 리트리버가 담은 것이 한 목록이 됩니다."""
    history: list[AnyMessage] = [HumanMessage("질문")]

    result = await _model_node(
        {MESSAGES: history, READ_NOTES: {"n-tool": "도구로 연 회의"}}, _context()
    )

    assert result[READ_NOTES] == {"n-tool": "도구로 연 회의", "n-scoped": "범위 회의"}


class _Interrupt:
    def __init__(self, asked_at: float) -> None:
        self.value = {
            "approval_id": "ap-1",
            "tool_call_id": "c1",
            "tool": "linear_create_issue",
            ASKED_AT: asked_at,
        }


class _Snapshot:
    def __init__(self, values: dict[str, Any], interrupts: tuple[Any, ...] = ()) -> None:
        self.values = values
        self.interrupts = interrupts


class _ResumedGraph:
    """멈춰 선 자리에서 재개되는 그래프입니다. 재개 뒤에는 답이 굳어 있습니다."""

    def __init__(self, asked_at: float, read_notes: dict[str, str]) -> None:
        self._asked_at = asked_at
        self._read_notes = read_notes
        self._resumed = False

    def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self._resumed = True

        async def items() -> AsyncIterator[Any]:
            return
            yield

        return items()

    async def aget_state(self, config: Any) -> _Snapshot:
        if not self._resumed:
            return _Snapshot({TURN_CONTENT: ""}, (_Interrupt(self._asked_at),))
        return _Snapshot({TURN_CONTENT: "답", READ_NOTES: self._read_notes})


def _session(graph: Any, context: AgentContext, now: float) -> GraphSession:
    events = GraphEvents(
        default_catalog(RENDERING),
        lambda _: False,
        RENDERING.narration_chars,
        context.references,
        answers=frozenset(),
        hold_chars=RENDERING.plan_hold_chars,
    )
    return GraphSession(graph, context, events, 10, [], clock=lambda: now)


async def test_재개_조각은_카드가_적어_둔_시각으로_대기를_잰다() -> None:
    """1차와 재개가 다른 프로세스여도 interrupt payload 는 checkpoint 에 있습니다."""
    context = _context()
    session = _session(_ResumedGraph(asked_at=1000.0, read_notes={}), context, now=1030.0)

    async for _ in session.stream(resume=ApprovalDecision.APPROVED):
        pass

    assert context.metrics.approval_wait == 30.0


async def test_재개_조각의_근거는_state_에서_온다() -> None:
    """이 프로세스의 `AgentContext` 는 비어 있습니다. 1차가 state 에 실은 것이 `refs` 에 서야 합니다."""
    context = _context()
    session = _session(
        _ResumedGraph(asked_at=0.0, read_notes={"n-tool": "도구로 연 회의"}), context, now=1.0
    )

    found = [event async for event in session.stream(resume=ApprovalDecision.APPROVED)]

    assert isinstance(found[-1], TurnFinished) and [r.id for r in found[-1].refs] == ["n-tool"]


class _RefusingGraph(_ResumedGraph):
    """그래프 안에서 서비스가 스스로 거절한 턴입니다."""

    def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        async def items() -> AsyncIterator[Any]:
            raise DomainError("근거가 없습니다")
            yield

        return items()


async def test_거절로_끝난_턴도_어디서_거절했는지_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """error 프레임만 나가고 로그가 없으면 사용자가 본 실패를 운영에서 찾을 길이 없습니다."""
    session = _session(_RefusingGraph(asked_at=0.0, read_notes={}), _context(), now=0.0)

    with caplog.at_level(logging.WARNING, logger="heymoa.infrastructure.agent.chatbot.session"):
        async for _ in session.stream():
            pass

    assert "chat_id=c1" in caplog.text and "where=" in caplog.text


class _Citing:
    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return AIMessage("맡기로 했습니다[N1].")


async def test_모델_노드가_턴_본문에는_표식을_걷어_싣는다() -> None:
    """`TurnFinished.content` 가 server 히스토리가 됩니다. 스트림과 같이 걷어야 불변식이 섭니다."""
    profile = _profile()
    node = build_model_node(
        profile,
        _Citing(),  # type: ignore[arg-type]
        StaticPrompts({PROMPT: "지시"}),
        Binding(profile, []),
        _Reading(),
        profile.limits.history,
    )

    result = await node({MESSAGES: [HumanMessage("질문")]}, Runtime(context=_context()))

    assert result[TURN_CONTENT] == "맡기로 했습니다."


class _AnsweredGraph(_ResumedGraph):
    """표식 있는 답이 checkpoint 에 굳은 턴입니다."""

    async def aget_state(self, config: Any) -> _Snapshot:
        messages = [HumanMessage("질문"), AIMessage("가[N1].\n나[N9].\n다.")]
        return _Snapshot({TURN_CONTENT: "가.\n나.\n다.", MESSAGES: messages})


async def test_턴을_끝내면_인용_관문_수를_남긴다() -> None:
    """막지 않고 셉니다. 줄 셋 중 표식 없는 줄 하나, 번호표에 없는 번호 하나입니다."""
    context = _context()
    context.references.notes.label_of("n-scoped")
    session = _session(_AnsweredGraph(asked_at=0.0, read_notes={}), context, now=0.0)

    async for _ in session.stream():
        pass

    metrics = context.metrics
    assert (metrics.claims, metrics.uncited_claims, metrics.unknown_marks) == (3, 1, 1)


class _LoopingGraph(_ResumedGraph):
    """갈래를 오가다 한도를 넘은 턴입니다."""

    def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        async def items() -> AsyncIterator[Any]:
            raise GraphRecursionError("한도")
            yield

        return items()


async def test_한도를_넘은_턴도_어느_턴인지_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """대화 id 만 남으면 한 대화의 여러 턴 중 어느 것이 넘었는지 못 찾습니다."""
    context = replace(_context(), turn=ChatTurn("c1", "질문", "w1", turn_id="t-9"))
    session = _session(_LoopingGraph(asked_at=0.0, read_notes={}), context, now=0.0)

    with caplog.at_level(logging.WARNING, logger="heymoa.infrastructure.agent.chatbot.session"):
        async for _ in session.stream():
            pass

    assert "turn_id=t-9" in caplog.text


async def test_모델_노드가_앞_왕복의_답과_줄을_바꿔_잇는다() -> None:
    """스트림이 같은 자리에 줄을 넣으므로 토큰을 이은 결과와 `message_end.content` 가 같습니다."""
    result = await _model_node(
        {MESSAGES: [HumanMessage("질문")], TURN_CONTENT: "요청드리겠습니다."}, _context()
    )

    assert result[TURN_CONTENT] == "요청드리겠습니다.\n답입니다"


class _ContinuedGraph(_ResumedGraph):
    """승인 앞 조각이 안내 문장을 흘린 채 멈춘 턴입니다. 재개 뒤 답이 이어 붙습니다."""

    def astream(self, payload: Any, **kwargs: Any) -> AsyncIterator[Any]:
        self._resumed = True

        async def items() -> AsyncIterator[Any]:
            yield (), "updates", {ANSWERS: {MESSAGES: [AIMessage("만들었습니다.")]}}

        return items()

    async def aget_state(self, config: Any) -> _Snapshot:
        if not self._resumed:
            return _Snapshot({TURN_CONTENT: "만들겠습니다."}, (_Interrupt(0.0),))
        return _Snapshot({TURN_CONTENT: "만들겠습니다.\n만들었습니다."})


async def test_재개_조각의_토큰은_앞_조각이_흘린_답과_줄을_바꿔_잇는다() -> None:
    """승인 앞 조각과 재개 조각의 토큰을 이은 것이 `message_end.content` 와 같아야 합니다."""
    context = _context()
    events = GraphEvents(
        default_catalog(RENDERING),
        lambda _: False,
        RENDERING.narration_chars,
        context.references,
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
    )
    graph: Any = _ContinuedGraph(0.0, {})
    session = GraphSession(graph, context, events, 10, [], clock=lambda: 1.0)

    found = [event async for event in session.stream(resume=ApprovalDecision.APPROVED)]

    assert [each.delta for each in found if isinstance(each, TextDelta)] == ["\n만들었습니다."]


class _Planning:
    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return AIMessage(
            "회의록을 찾아보겠습니다.",
            tool_calls=[{"name": "meeting_summary", "id": "c1", "args": {}}],
        )


async def test_도구를_부르는_응답의_글은_턴_본문에_안_싣는다() -> None:
    """계획 문장은 단계 줄로만 보입니다. 본문에 실으면 저장된 답이 두 덩어리가 됩니다."""
    profile = _profile()
    node = build_model_node(
        profile,
        _Planning(),  # type: ignore[arg-type]
        StaticPrompts({PROMPT: "지시"}),
        Binding(profile, []),
        _Reading(),
        profile.limits.history,
    )

    result = await node({MESSAGES: [HumanMessage("질문")]}, Runtime(context=_context()))

    assert result[TURN_CONTENT] == ""


def test_생각_문장은_첫_답_시각으로_세지_않는다() -> None:
    """첫 표시(`first_token_ms`)는 진행 줄도 셉니다. 답 본문이 언제 떴는지는 따로 남깁니다."""
    context = _context()
    session = _session(_ResumedGraph(asked_at=0.0, read_notes={}), context, now=0.0)

    session._record_event(ThinkingDelta("찾아보겠습니다"))

    assert (context.metrics.first_output is not None, context.metrics.first_answer) == (True, None)


LONG_OPENING = (
    "회의록 세 개를 차례로 열어 담당과 기한을 하나씩 대조하고, 바뀐 것이 있으면 이전 값까지 함께 찾아보겠습니다. "
    * 2
)


class _LongPlanning:
    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return AIMessage(
            LONG_OPENING, tool_calls=[{"name": "meeting_summary", "id": "c1", "args": {}}]
        )


async def test_앞머리_한도를_넘긴_글은_도구를_불러도_턴_본문에_남긴다() -> None:
    """스트림은 한도를 넘긴 글을 이미 답으로 흘립니다. 본문에서 빼면 화면과 새로고침 뒤가 달라집니다."""
    profile = _profile()
    node = build_model_node(
        profile,
        _LongPlanning(),  # type: ignore[arg-type]
        StaticPrompts({PROMPT: "지시"}),
        Binding(profile, []),
        _Reading(),
        profile.limits.history,
    )

    result = await node({MESSAGES: [HumanMessage("질문")]}, Runtime(context=_context()))

    assert result[TURN_CONTENT] == LONG_OPENING
