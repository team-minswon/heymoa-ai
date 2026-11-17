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
from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.model import build_model_node
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.prompts.template import Sections
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import PHRASES, RENDERING

PROMPT = "chat/scoped"  # 탐색 agent 가 없는 profile 이라 직결용 지시문입니다


@tool("notes_read", response_format="content_and_artifact")
def _notes_read(note_id: str) -> tuple[str, None]:
    """노트를 읽습니다."""
    return "읽었습니다", None


class _Model:
    """`bind_tools`가 받은 인자를 받아 적고, 시킨 만큼 도구를 부릅니다."""

    def __init__(self, calls: int = 0) -> None:
        self.bound: dict[str, Any] = {}
        self._calls = calls

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_Model":
        self.bound = dict(kwargs)
        return self

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return AIMessage(
            content="답입니다",
            id="gen-1",
            tool_calls=[
                {"name": "notes_read", "args": {"note_id": f"n{index}"}, "id": f"c{index}"}
                for index in range(self._calls)
            ],
        )


class _NoContext(Retriever):
    async def build_sections(self, context: AgentContext) -> Sections:
        return {"notes": "근거"}

    def excluded_note(self, turn: ChatTurn) -> str | None:
        return None


def _profile() -> ResolvedProfile:
    spec = ProfileSpec(
        orchestrator=OrchestratorSpec(
            model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt=PROMPT
        ),
    )
    return ResolvedProfile(
        key="note",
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
    turn = ChatTurn(
        chat_id="c1",
        message="노트 넷을 비교해 주세요",
        workspace_id="w1",
        note_ids=("n1",),
    )
    context = AgentContext(
        turn=turn,
        credentials=ToolCredentialsDto(values={}),
        sources=None,  # type: ignore[arg-type]
        metrics=TurnMetrics(feature=CHAT, run_key="c1"),
        reads=turn_reads(),
    )
    return Runtime(context=context)


async def _answered(calls: int, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    """모델 노드를 한 번 돌리고 `bind_tools`가 받은 인자를 냅니다."""
    profile = _profile()
    model = _Model(calls)
    node = build_model_node(
        lambda _: (profile, model),  # type: ignore[arg-type,return-value]
        StaticPrompts({PROMPT: "지시"}),
        Binding(profile, [_notes_read], phrases=PHRASES),
        _NoContext(),
        profile.limits.history,
    )
    await node({MESSAGES: [HumanMessage("질문")]}, runtime)
    return model.bound


async def test_한_번에_여러_도구를_부를_수_있다() -> None:
    assert (await _answered(0, _runtime()))["parallel_tool_calls"] is True


async def test_도구_넷을_한_응답에_실어도_왕복은_하나다() -> None:
    """왕복을 세는 자리가 모델 노드입니다. 도구가 시작되는 자리에서 세면 넷이 됩니다."""
    runtime = _runtime()

    await _answered(4, runtime)

    assert runtime.context.metrics.tool_batches == 1


async def test_도구를_안_부른_응답은_왕복이_아니다() -> None:
    """그 응답이 최종 답입니다. 세면 도구 없는 턴이 왕복 하나로 남습니다."""
    runtime = _runtime()

    await _answered(0, runtime)

    assert runtime.context.metrics.tool_batches == 0


async def test_게이트웨이_호출_id를_실행_지표에_남긴다() -> None:
    """비용은 게이트웨이가 갖고 있습니다. 이 값이 그 기록으로 가는 열쇠입니다."""
    runtime = _runtime()

    await _answered(0, runtime)

    assert runtime.context.metrics.provider_request_ids == ["gen-1"]


def _integrations(*connected: str) -> str:
    from tests.factories.chat import context, turn
    from tests.factories.policies import chat_policy

    resolved = chat_policy().select_profile(turn())
    return Binding(resolved, [], phrases=PHRASES).integrations(context(*connected))


def test_연결_안_된_도구도_연결_상태_절에는_선다() -> None:
    """핸드오프를 숨기면 모델이 그 도구를 「없는 것」으로 읽어 「연결해 달라」고 못 합니다."""
    assert "Linear: 연결 안 됨" in _integrations()


def test_연결된_도구는_부를_핸드오프_이름과_선다() -> None:
    assert "Linear: 연결됨 (handoff_linear)" in _integrations("linear")


def test_맡기지_않는_구조에서도_프로젝트_없는_턴에는_프로젝트_도구를_숨긴다() -> None:
    """맡기는 구조의 승인 지식 탐색과 같은 규칙입니다. 도구를 고정하며 직결 구조에서 빠졌던 자리입니다."""

    @tool
    def project_knowledge_read(item: str) -> str:
        """승인 지식을 읽습니다."""
        return item

    @tool
    def transcripts_search(query: str) -> str:
        """전사를 찾습니다."""
        return query

    profile = _profile()
    binding = Binding(
        profile,
        [project_knowledge_read, transcripts_search],
        project_only=frozenset({"project_knowledge_read"}),
    )

    assert [each.name for each in binding.visible(_runtime().context)] == ["transcripts_search"]  # type: ignore[union-attr]


def test_맡김을_끄면_승인_지식_탐색의_도구만_프로젝트_전용이다() -> None:
    """회의 탐색과 겹치는 도구까지 숨기면 프로젝트 없는 턴에서 회의를 못 찾습니다."""
    from heymoa.infrastructure.agent.chatbot.builder import _project_only
    from heymoa.infrastructure.policies.loading import load_policies
    from heymoa.infrastructure.tools import default_catalog
    from tests.factories.chat import turn
    from tests.factories.policies import tool_deps

    chat = load_policies().chat
    off = chat.model_copy(
        update={"delegation": chat.delegation.model_copy(update={"enabled": False})}
    )
    profile = off.select_profile(turn())

    names = _project_only(profile, default_catalog(RENDERING), tool_deps())

    assert sorted(names) == [
        "workspace_knowledge_relations",
        "workspace_project_item",
        "workspace_project_knowledge",
    ]
