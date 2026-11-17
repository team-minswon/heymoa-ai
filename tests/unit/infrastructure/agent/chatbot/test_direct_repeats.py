"""직결 도구가 같은 조회를 다시 돌지 않습니다 (APP-365).

provider 서브그래프에는 `exits.repeats`가 있는데 오케스트레이터 직결 도구에는 없습니다.
같은 `transcripts.search(query=...)`를 몇 번이든 다시 부를 수 있고, 상한은
`orchestrator_steps`뿐입니다. 실측에서 같은 GitHub 검색이 한 턴에 두 번 잡혔습니다.

**차단은 도구만 막고 답은 합니다.** 답 없는 `tool_call`이 남으면 다음 모델 호출이
400으로 죽습니다.
"""

from collections.abc import Sequence

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.interfaces.chat.context import ContextSource
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.branches.direct_tools import build_branch
from heymoa.infrastructure.agent.chatbot.graph_state import AgentState
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.rendering.data_tags import notice
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING

ALREADY = "같은 조회를 이미 했습니다"
FOUND = "찾았습니다"

runs: list[str] = []


@tool("search", response_format="content_and_artifact")
def _search(query: str) -> tuple[str, ToolResult]:
    """검색 도구입니다."""
    runs.append(query)
    return succeeded_with(FOUND)


@tool("flaky", response_format="content_and_artifact")
def _flaky(query: str) -> tuple[str, ToolResult]:
    """처음 한 번만 실패하는 도구입니다."""
    runs.append(query)
    return failed_with("잠시 실패했습니다") if len(runs) == 1 else succeeded_with(FOUND)


def _catalog() -> ToolCatalog:
    return ToolCatalog(
        (
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="s.search",
                bundle="s",
                kind="read",
                credential=None,
                build=lambda deps: _search,
            ),
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="s.flaky",
                bundle="s",
                kind="read",
                credential=None,
                build=lambda deps: _flaky,
            ),
        )
    )


class _NoSources(ContextSource):
    async def note(self, note_id: str) -> NoteSnapshotDto:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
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


async def _duplicate() -> str:
    return ALREADY


async def _run(
    calls: Sequence[tuple[str, str]], context: AgentContext | None = None
) -> list[AnyMessage]:
    """직결 갈래의 도구 노드만 그래프에 올려 호출을 차례로 돌립니다."""
    node = build_branch([_search, _flaky], _catalog(), _duplicate, _duplicate).graph
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    compiled = graph.compile()

    shared = context or _context()
    messages: list[AnyMessage] = [HumanMessage("일")]
    for index, (name, query) in enumerate(calls):
        messages.append(
            AIMessage("", tool_calls=[{"name": name, "args": {"query": query}, "id": f"c{index}"}])
        )
        result = await compiled.ainvoke({"messages": messages}, context=shared)
        messages = list(result["messages"])
    return messages


def _answers(messages: Sequence[AnyMessage]) -> list[ToolMessage]:
    return [each for each in messages if isinstance(each, ToolMessage)]


async def test_같은_검색을_두_번_부르면_한_번만_돈다() -> None:
    runs.clear()

    await _run([("search", "회의"), ("search", "회의")])

    assert runs == ["회의"]


async def test_막힌_호출도_같은_id로_답한다() -> None:
    """답이 없으면 다음 모델 호출이 400으로 죽습니다."""
    runs.clear()

    messages = await _run([("search", "회의"), ("search", "회의")])

    assert _answers(messages)[-1].tool_call_id == "c1"


async def test_막힌_호출은_앞의_결과를_보라고_답한다() -> None:
    runs.clear()

    messages = await _run([("search", "회의"), ("search", "회의")])

    assert _answers(messages)[-1].content == notice(ALREADY)


async def test_인자가_다르면_둘_다_돈다() -> None:
    runs.clear()

    await _run([("search", "회의"), ("search", "일정")])

    assert runs == ["회의", "일정"]


async def test_실패한_호출은_같은_인자로_다시_돈다() -> None:
    """실패한 것은 반복이 아니라 재시도입니다. 막으면 한 번 실패한 도구를 영영 못 씁니다."""
    runs.clear()

    await _run([("flaky", "회의"), ("flaky", "회의")])

    assert runs == ["회의", "회의"]


async def test_다른_턴에서는_같은_검색이_다시_돈다() -> None:
    """판정 범위는 이 턴입니다. 턴을 넘겨 막으면 어제 물어본 것을 오늘 못 찾습니다."""
    runs.clear()

    await _run([("search", "회의")])
    await _run([("search", "회의")])

    assert runs == ["회의", "회의"]
