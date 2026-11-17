"""승인 게이트. **바인딩이 아니라 실행 노드에 있습니다.**

바인딩에 걸면 모델이 이름을 지어내 우회합니다. 그래서 실행 직전에 다시 봅니다
(`behaviors.md`). 이 파일은 그 실행 노드를 실제 그래프로 돌립니다.
"""

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest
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
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo
from heymoa.infrastructure.agent.chatbot.graph_state import ProviderState
from heymoa.infrastructure.agent.chatbot.providers.guards import allow_all
from heymoa.infrastructure.agent.chatbot.providers.nodes.tools import NOT_ALLOWED, build_tools_node
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.rendering.data_tags import notice
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING, tool_deps

REJECTED = "사용자가 거절했습니다"
EXECUTED = "실행됐습니다"


@tool("danger_write", response_format="content_and_artifact")
def _danger_write(what: str) -> tuple[str, ToolResult]:
    """쓰기 도구입니다."""
    return succeeded_with(EXECUTED)


@tool("safe_read", response_format="content_and_artifact")
def _safe_read(what: str) -> tuple[str, ToolResult]:
    """읽기 도구입니다."""
    return succeeded_with(EXECUTED)


def _catalog(write: Any = _danger_write, read: Any = _safe_read) -> ToolCatalog:
    return ToolCatalog(
        (
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="danger.write",
                bundle="danger",
                kind="write",
                credential=None,
                build=lambda deps: write,
            ),
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="safe.read",
                bundle="safe",
                kind="read",
                credential=None,
                build=lambda deps: read,
            ),
        )
    )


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


class _NoSources(ContextSource):
    """이 테스트의 도구는 컨텍스트를 안 봅니다. 부르면 그게 회귀입니다."""

    async def note(self, note_id: str) -> NoteSnapshotDto:
        raise AssertionError("도구가 컨텍스트를 부르지 않아야 합니다")

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        raise AssertionError("도구가 컨텍스트를 부르지 않아야 합니다")

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        raise AssertionError("도구가 컨텍스트를 부르지 않아야 합니다")

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("도구가 컨텍스트를 부르지 않아야 합니다")

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        raise AssertionError("이 테스트는 요약을 읽지 않습니다")

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        raise AssertionError("이 테스트는 화자 현황을 읽지 않습니다")

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        raise AssertionError("이 테스트는 최근 발언을 읽지 않습니다")


async def _run(
    tool_name: str,
    approvals: dict[str, ApprovalDecision],
    *,
    guard: Any = allow_all,
    write: Any = _danger_write,
    read: Any = _safe_read,
    protect: float | None = None,
) -> list[AnyMessage]:
    """실행 노드 하나만 그래프에 올려서 돌립니다."""
    catalog = _catalog(write, read)
    node = build_tools_node(
        {"work": ("danger", "safe")},
        catalog,
        tool_deps(search=_NoSearch()),
        _rejection,
        guard,
        **({} if protect is None else {"write_protect_seconds": protect}),
    )
    graph = StateGraph(ProviderState, context_schema=AgentContext, input_schema=ProviderState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    compiled = graph.compile()
    state: ProviderState = {
        "handoff": {"provider": "test", "intent": "work", "task": "일", "tool_call_id": "h1"},
        "provider_messages": [
            HumanMessage("일"),
            AIMessage("", tool_calls=[{"name": tool_name, "args": {"what": "x"}, "id": "c1"}]),
        ],
        "provider_approvals": approvals,
    }
    result = await compiled.ainvoke(state, context=_context())
    return list(result["provider_messages"])


class _NoSearch(TranscriptReader):
    """검색 도구를 안 부르는 테스트라 빈 구현입니다."""

    async def replace_all(self, note_id: str, chunks: Sequence[TranscriptUnitVo]) -> None:
        return None

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        return []

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset()


async def _rejection() -> str:
    return REJECTED


async def test_승인이_없으면_거절_문구가_답으로_남는다() -> None:
    """호출을 지우지 않습니다. 지우면 대응 없는 tool_call이 남습니다."""
    messages = await _run("danger_write", {})
    assert messages[-1].content == notice(REJECTED)


async def test_거절도_같은_tool_call_id로_답한다() -> None:
    messages = await _run("danger_write", {})
    assert isinstance(messages[-1], ToolMessage) and messages[-1].tool_call_id == "c1"


@pytest.mark.parametrize("decision", [ApprovalDecision.REJECTED, ApprovalDecision("REJECTED")])
async def test_거절_결정이면_실행되지_않는다(decision: ApprovalDecision) -> None:
    messages = await _run("danger_write", {"c1": decision})
    assert messages[-1].content == notice(REJECTED)


async def test_승인하면_쓰기가_실행된다() -> None:
    messages = await _run("danger_write", {"c1": ApprovalDecision.APPROVED})
    assert EXECUTED in str(messages[-1].content)


async def test_문자열로_돌아온_승인도_통과한다() -> None:
    """checkpoint 역직렬화가 StrEnum을 순수 str로 돌려줄 수 있습니다. `is`로 보면
    승인이 조용히 거절로 뒤집힙니다."""
    messages = await _run("danger_write", {"c1": "APPROVED"})  # type: ignore[dict-item]
    assert EXECUTED in str(messages[-1].content)


async def test_읽기는_승인_없이_실행된다() -> None:
    messages = await _run("safe_read", {})
    assert EXECUTED in str(messages[-1].content)


async def test_intent에_없는_도구는_실행되지_않는다() -> None:
    catalog = _catalog()
    node = build_tools_node(
        {"work": ("safe",)},
        catalog,
        tool_deps(search=_NoSearch()),
        _rejection,
        allow_all,
    )
    graph = StateGraph(ProviderState, context_schema=AgentContext, input_schema=ProviderState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    state: ProviderState = {
        "handoff": {"provider": "t", "intent": "work", "task": "일", "tool_call_id": "h1"},
        "provider_messages": [
            AIMessage("", tool_calls=[{"name": "danger_write", "args": {"what": "x"}, "id": "c1"}])
        ],
        "provider_approvals": {"c1": ApprovalDecision.APPROVED},
    }
    result = await graph.compile().ainvoke(state, context=_context())
    assert result["provider_messages"][-1].content == notice(NOT_ALLOWED)


async def test_provider_규칙이_막으면_승인해도_실행되지_않는다() -> None:
    def block(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
        return "이 작업에서는 안 됩니다"

    messages = await _run("danger_write", {"c1": ApprovalDecision.APPROVED}, guard=block)
    assert messages[-1].content == notice("이 작업에서는 안 됩니다")


class _SlowWrite:
    """외부 쓰기를 흉내 냅니다. 요청이 나가면 `sent`, 응답까지 받으면 `done` 이 남습니다."""

    def __init__(self, seconds: float) -> None:
        self.sent = 0
        self.done = 0
        self.tool = self._build(seconds)

    def _build(self, seconds: float) -> Any:
        outer = self

        @tool("danger_write", response_format="content_and_artifact")
        async def danger_write(what: str) -> tuple[str, ToolResult]:
            """쓰기 도구입니다."""
            outer.sent += 1
            await asyncio.sleep(seconds)
            outer.done += 1
            return succeeded_with(EXECUTED)

        return danger_write


async def _cancel_midway(tool_name: str = "danger_write", **kwargs: Any) -> None:
    run = asyncio.create_task(_run(tool_name, {"c1": ApprovalDecision.APPROVED}, **kwargs))
    await asyncio.sleep(0.05)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


async def test_승인된_쓰기는_취소가_와도_보호_시간_안에_끝까지_실행된다() -> None:
    """중지·턴 상한·드레인 컷은 모두 태스크 취소입니다. 쓰기가 중간에 끊기면 외부에는 반영됐는데
    응답을 못 받아 재승인이 쓰기를 두 번 냅니다."""
    write = _SlowWrite(0.2)

    await _cancel_midway(write=write.tool, protect=2.0)

    assert (write.sent, write.done) == (1, 1)


async def test_보호_시간을_넘기는_쓰기는_기다리지_않고_취소를_올린다() -> None:
    write = _SlowWrite(5.0)
    started = asyncio.get_running_loop().time()

    await _cancel_midway(write=write.tool, protect=0.1)

    assert asyncio.get_running_loop().time() - started < 1.0
    assert (write.sent, write.done) == (1, 0)


async def test_읽기는_보호하지_않고_바로_끊는다() -> None:
    reads = _SlowWrite(0.0)

    @tool("safe_read", response_format="content_and_artifact")
    async def safe_read(what: str) -> tuple[str, ToolResult]:
        """읽기 도구입니다."""
        reads.sent += 1
        await asyncio.sleep(5.0)
        reads.done += 1
        return succeeded_with(EXECUTED)

    started = asyncio.get_running_loop().time()

    await _cancel_midway("safe_read", read=safe_read, protect=2.0)

    assert asyncio.get_running_loop().time() - started < 1.0
    assert reads.done == 0
