"""오케스트레이터가 모델에 도구를 어떻게 붙이나 (APP-365).

**한 번에 여러 도구를 부르게 둡니다.** 노트 넷을 읽는 턴이 지금은 왕복 넷이고, 왕복
하나마다 모델 호출이 하나씩 더 붙습니다. 실측에서 그 몫이 총 소요의 72~99%였습니다.

이 플래그가 조용히 `False`로 돌아가면 아무 테스트도 안 빨개지고 대기 시간만 늘어납니다.
되돌리는 조건은 `docs/decisions/2026-08-06-parallel-direct-tool-calls.md`에 있습니다.
"""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.runtime import Runtime

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.policies.chat import (
    HistoryLimits,
    ProfileSpec,
    ResolvedProfile,
    TurnLimits,
)
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.domain.entities.chat import ChatKind, ChatScope, ChatTurn
from heymoa.infrastructure.agent.context.retrievers.base import Retriever
from heymoa.infrastructure.agent.orchestrator.binding import Binding
from heymoa.infrastructure.agent.orchestrator.model import build_model_node
from heymoa.infrastructure.agent.state import MESSAGES
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext

PROMPT = "chat/note"


@tool("notes_read", response_format="content_and_artifact")
def _notes_read(note_id: str) -> tuple[str, None]:
    """노트를 읽습니다."""
    return "읽었습니다", None


class _Model:
    """`bind_tools`가 받은 인자만 받아 적습니다."""

    def __init__(self) -> None:
        self.bound: dict[str, Any] = {}

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_Model":
        self.bound = dict(kwargs)
        return self

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return AIMessage(content="답입니다")


class _NoContext(Retriever):
    async def block(self, context: AgentContext) -> str:
        return "근거"

    def excluded_note(self, turn: ChatTurn) -> str | None:
        return None


def _profile() -> ResolvedProfile:
    spec = ProfileSpec(
        orchestrator=NodeSpec(model="gpt-5.6-luna", effort=Effort.LOW, prompt=PROMPT),
        context="whole_note",
        scopes=("note",),
        tools=("notes.read",),
        providers=(),
    )
    return ResolvedProfile(
        key="note",
        spec=spec,
        providers={},
        limits=TurnLimits(
            orchestrator_steps=50, history=HistoryLimits(demote_after=4, max_chars=1000)
        ),
    )


def _runtime() -> Runtime[AgentContext]:
    turn = ChatTurn(
        chat_id="c1",
        message="노트 넷을 비교해 주세요",
        scope=ChatScope.NOTE,
        workspace_id="w1",
        chat_kind=ChatKind.PERSONAL,
        note_id="n1",
    )
    context = AgentContext(
        turn=turn,
        credentials=ToolCredentials(values={}),
        sources=None,  # type: ignore[arg-type]
        metrics=TurnMetrics(feature=CHAT, run_key="c1"),
    )
    return Runtime(context=context)


async def _bound() -> dict[str, Any]:
    profile = _profile()
    model = _Model()
    node = build_model_node(
        profile,
        model,  # type: ignore[arg-type]
        StaticPrompts({PROMPT: "지시"}),
        Binding(profile, [_notes_read]),
        _NoContext(),
        profile.limits.history,
    )
    await node({MESSAGES: [HumanMessage("질문")]}, _runtime())
    return model.bound


async def test_한_번에_여러_도구를_부를_수_있다() -> None:
    assert (await _bound())["parallel_tool_calls"] is True
