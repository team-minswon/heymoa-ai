"""오케스트레이터가 모델에 무엇을 어떤 순서로 싣나.

**캐시는 앞에서부터 일치하는 구간만 먹습니다.** 매 턴 바뀌는 것이 앞에 서면 그 뒤가
전부 무효라, 순서가 틀려도 오류는 안 나고 요금과 지연만 오릅니다. 그래서 여기서 봅니다.
"""

from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.runtime import Runtime

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.policies.chat import (
    HistoryLimits,
    OrchestratorSpec,
    ProfileSpec,
    ResolvedProfile,
    TurnLimits,
)
from heymoa.application.policies.nodes import Effort
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.model import build_model_node
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, REFERENCES
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.template import Sections
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING

PROMPT = "chat/scoped"  # 탐색 agent 가 없는 profile 이라 직결용 지시문입니다
INSTRUCTION = "지시"
BLOCK = "이 질문의 범위"


class _Capturing:
    """받은 메시지를 그대로 모아 둡니다. 도구는 안 붙입니다."""

    def __init__(self) -> None:
        self.seen: list[AnyMessage] = []

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        self.seen = list(messages)
        return AIMessage("답입니다")


class _Block(Retriever):
    async def build_sections(self, context: AgentContext) -> Sections:
        return {"notes": BLOCK}

    def excluded_note(self, turn: ChatTurn) -> str | None:
        return None


def _profile() -> ResolvedProfile:
    spec = ProfileSpec(
        orchestrator=OrchestratorSpec(
            model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt=PROMPT
        ),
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


def _runtime() -> Runtime[AgentContext]:
    turn = ChatTurn(chat_id="c1", message="질문", workspace_id="w1", note_ids=("n1",))
    context = AgentContext(
        turn=turn,
        credentials=ToolCredentialsDto(values={}),
        sources=None,  # type: ignore[arg-type]
        metrics=TurnMetrics(feature=CHAT, run_key="c1"),
        reads=turn_reads(),
    )
    return Runtime(context=context)


async def _sent(history: list[AnyMessage]) -> list[str]:
    """모델 노드를 한 번 돌리고 실린 메시지 본문을 순서대로 냅니다."""
    profile = _profile()
    model = _Capturing()
    node = build_model_node(
        lambda _: (profile, model),  # type: ignore[arg-type,return-value]
        StaticPrompts({PROMPT: INSTRUCTION}),
        Binding(profile, []),
        _Block(),
        profile.limits.history,
    )
    await node({MESSAGES: history}, _runtime())
    return [str(message.content) for message in model.seen]


async def test_지시가_맨_앞에_선다() -> None:
    """배포 사이에만 바뀌는 것이 접두사의 머리입니다."""
    assert (await _sent([HumanMessage("질문")]))[0] == INSTRUCTION


async def test_검색_블록이_이력_앞에_선다() -> None:
    """**근거가 질문보다 먼저 옵니다.** 뒤로 옮기면 도구를 고르는 판단이 근거를 못 보고,
    골든셋의 도구 선택이 실행마다 흔들립니다. 무엇을 얼마나 쟀는지는
    `docs/issues/APP-520-gateway-cutover/report.md` 에 있습니다.
    """
    assert (await _sent([HumanMessage("질문")])) == [INSTRUCTION, BLOCK, "질문"]


class _Numbering(Retriever):
    """리트리버가 이번 턴에 새 회의록을 실으며 번호를 매기는 것을 흉내 냅니다."""

    async def build_sections(self, context: AgentContext) -> Sections:
        return {"notes": context.references.notes.label_of("n-new")}


async def test_지난_턴의_번호표를_깔고_이번_턴의_표를_다시_쓴다() -> None:
    """번호가 턴마다 다시 매겨지면 이력의 `notes_read(note="N1")` 이 다른 회의록을 가리킵니다."""
    profile = _profile()
    node = build_model_node(
        lambda _: (profile, _Capturing()),  # type: ignore[arg-type,return-value]
        StaticPrompts({PROMPT: INSTRUCTION}),
        Binding(profile, []),
        _Numbering(),
        profile.limits.history,
    )
    runtime = _runtime()

    written = await node(
        {MESSAGES: [HumanMessage("질문")], REFERENCES: {"notes": ["n-old"]}}, runtime
    )

    assert (runtime.context.references.notes.label_of("n-old"), written[REFERENCES]["notes"]) == (
        "N1",
        ["n-old", "n-new"],
    )


class _Counting(Retriever):
    """몇 번 조립했는지 셉니다."""

    def __init__(self) -> None:
        self.built = 0

    async def build_sections(self, context: AgentContext) -> Sections:
        self.built += 1
        return {"notes": BLOCK}


async def test_한_턴의_도구_왕복은_근거를_한_번만_조립한다() -> None:
    """왕복마다 다시 조립하면 승인 지식 HTTP 와 목록 조회가 왕복 수만큼 되풀이됩니다."""
    profile = _profile()
    retriever = _Counting()
    node = build_model_node(
        lambda _: (profile, _Capturing()),  # type: ignore[arg-type,return-value]
        StaticPrompts({PROMPT: INSTRUCTION}),
        Binding(profile, []),
        retriever,
        profile.limits.history,
    )
    runtime = _runtime()

    await node({MESSAGES: [HumanMessage("질문")]}, runtime)
    await node({MESSAGES: [HumanMessage("질문")]}, runtime)

    assert retriever.built == 1
