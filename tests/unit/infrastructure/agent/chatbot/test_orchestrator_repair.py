"""인용 실패가 난 답을 오케스트레이터가 한 번만 고쳐 쓰나.

코드로 확정되는 실패는 번호표에 없는 번호뿐입니다(문턱을 주면 표식 없는 줄의 비율도).
고친 답도 실패면 다시 고치지 않고 그대로 냅니다.
"""

from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.runtime import Runtime

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.notes import NoteProposalsDto, NoteSummaryDto, SpokenLineDto
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.application.policies.chat import (
    HistoryLimits,
    OrchestratorSpec,
    ProfileSpec,
    RepairSpec,
    ResolvedProfile,
    TurnLimits,
)
from heymoa.application.policies.nodes import Effort
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES, TURN_CONTENT
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.model import build_model_node
from heymoa.infrastructure.agent.chatbot.orchestrator.repair import REPAIR_PROMPT
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.prompts.template import Sections
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import PHRASES, RENDERING

PROMPT = "chat/scoped"


class _Scripted:
    """대본대로 답하고 받은 메시지를 적습니다."""

    def __init__(self, *replies: str) -> None:
        self._replies = [AIMessage(reply) for reply in replies]
        self.received: list[list[Any]] = []

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        self.received.append(list(messages))
        return self._replies[len(self.received) - 1]


class _Nothing(Retriever):
    async def build_sections(self, context: AgentContext) -> Sections:
        return {"scope": "범위"}

    def excluded_note(self, turn: ChatTurn) -> str | None:
        return None


class _NoSources(ContextSource):
    async def note(self, note_id: str) -> Any:
        raise AssertionError("조회를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> Any:
        raise AssertionError("조회를 안 씁니다")

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        raise AssertionError("조회를 안 씁니다")

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("조회를 안 씁니다")

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        raise AssertionError("이 테스트는 요약을 읽지 않습니다")

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        raise AssertionError("이 테스트는 화자 현황을 읽지 않습니다")

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("이 테스트는 최근 발언을 읽지 않습니다")


def _profile(repair: RepairSpec) -> ResolvedProfile:
    spec = ProfileSpec(
        orchestrator=OrchestratorSpec(
            model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt=PROMPT
        ),
    )
    return ResolvedProfile(
        key="chat",
        spec=spec,
        providers={},
        repair=repair,
        limits=TurnLimits(
            orchestrator_steps=50,
            max_concurrent_reads=6,
            history=HistoryLimits(intact_turns=1, max_chars=1000),
            rendering=RENDERING,
        ),
    )


def _context() -> AgentContext:
    context = AgentContext(
        turn=ChatTurn(chat_id="c1", message="질문", workspace_id="w1"),
        credentials=ToolCredentialsDto(values={}),
        sources=_NoSources(),
        metrics=TurnMetrics(feature=CHAT, run_key="c1"),
        reads=turn_reads(),
    )
    context.references.notes.label_of("note-a")
    return context


async def _answer(
    model: _Scripted,
    repair: RepairSpec | None = None,
    context: AgentContext | None = None,
) -> dict[str, Any]:
    profile = _profile(repair or RepairSpec(enabled=True))
    node = build_model_node(
        lambda _: (profile, model),  # type: ignore[arg-type,return-value]
        StaticPrompts({PROMPT: "지시", REPAIR_PROMPT: "고쳐 쓰세요"}),
        Binding(profile, [], phrases=PHRASES),
        _Nothing(),
        profile.limits.history,
    )
    history: list[AnyMessage] = [HumanMessage("질문")]
    result: dict[str, Any] = await node({MESSAGES: history}, Runtime(context=context or _context()))
    return result


async def test_인용_실패가_없으면_다시_부르지_않는다() -> None:
    model = _Scripted("정했습니다 [N1].")

    await _answer(model)

    assert len(model.received) == 1


async def test_없는_번호를_달면_한_번_고쳐_쓴다() -> None:
    model = _Scripted("정했습니다 [N99].", "정했습니다 [N1].")

    result = await _answer(model)

    assert result[MESSAGES][-1].content == "정했습니다 [N1]."


async def test_고친_답이_저장될_답이_된다() -> None:
    model = _Scripted("처음 답 [N99].", "고친 답 [N1].")

    result = await _answer(model)

    assert result[TURN_CONTENT] == "고친 답."


async def test_고쳐_쓰게_할_때_없는_번호를_알린다() -> None:
    """무엇이 틀렸는지 모르면 같은 번호를 또 답니다."""
    model = _Scripted("정했습니다 [N99].", "정했습니다 [N1].")

    await _answer(model)

    assert "N99" in str(model.received[1][-1].content)


async def test_고친_답도_실패면_다시_고치지_않는다() -> None:
    model = _Scripted("정했습니다 [N99].", "정했습니다 [N98].", "정했습니다 [N1].")

    result = await _answer(model)

    assert (len(model.received), result[MESSAGES][-1].content) == (2, "정했습니다 [N98].")


async def test_스위치가_꺼져_있으면_고쳐_쓰지_않는다() -> None:
    model = _Scripted("정했습니다 [N99].", "정했습니다 [N1].")

    await _answer(model, RepairSpec(enabled=False))

    assert len(model.received) == 1


async def test_고친_답이_관문을_넘으면_성공으로_센다() -> None:
    context = _context()

    await _answer(_Scripted("정했습니다 [N99].", "정했습니다 [N1]."), context=context)

    assert (context.metrics.repairs, context.metrics.repairs_passed) == (1, 1)


async def test_고친_답도_실패면_시도로만_센다() -> None:
    context = _context()

    await _answer(_Scripted("정했습니다 [N99].", "정했습니다 [N98]."), context=context)

    assert (context.metrics.repairs, context.metrics.repairs_passed) == (1, 0)
