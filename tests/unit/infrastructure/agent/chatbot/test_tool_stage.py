"""도구가 먹은 시간이 `tool_ms`로 갈리나 (APP-319).

실행 자리가 둘입니다. 직결 갈래와 provider 서브그래프입니다. 한 곳만 재면 나머지
갈래의 도구 시간이 0으로 남고, 그 시간은 잔차나 모델 몫으로 넘어갑니다.

반대쪽도 봅니다. **실행까지 못 간 호출은 도구 시간이 아닙니다.** 거절 문구를
프롬프트에서 받아오는 데 걸린 시간까지 도구가 먹은 것으로 세면, 승인을 안 받은 턴이
도구가 느린 턴으로 읽힙니다.
"""

import asyncio
import time
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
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
from heymoa.infrastructure.agent.chatbot.branches.direct_tools import build_branch
from heymoa.infrastructure.agent.chatbot.graph_state import AgentState, ProviderState
from heymoa.infrastructure.agent.chatbot.providers.guards import allow_all
from heymoa.infrastructure.agent.chatbot.providers.nodes.tools import build_tools_node
from heymoa.infrastructure.observability import CHAT, TOOL, TurnMetrics
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import turn_reads
from tests.factories.policies import RENDERING, tool_deps

WORK = 0.02
"""도구가 일하는 시간입니다. 벽시계라 하한으로만 봅니다."""

FLOOR = 19
"""반올림과 스케줄러 지연을 감안한 하한(ms)입니다."""


@tool("slow_read", response_format="content_and_artifact")
def _slow_read(what: str) -> tuple[str, ToolResult]:
    """일하는 읽기 도구입니다."""
    time.sleep(WORK)
    return succeeded_with("읽었습니다")


@tool("slow_boom", response_format="content_and_artifact")
def _slow_boom(what: str) -> tuple[str, ToolResult]:
    """일하다 터지는 도구입니다."""
    time.sleep(WORK)
    raise RuntimeError("도구가 죽었습니다")


@tool("slow_write", response_format="content_and_artifact")
def _slow_write(what: str) -> tuple[str, ToolResult]:
    """승인을 받아야 하는 쓰기 도구입니다."""
    time.sleep(WORK)
    return succeeded_with("썼습니다")


def _catalog() -> ToolCatalog:
    return ToolCatalog(
        (
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="slow.read",
                bundle="slow",
                kind="read",
                credential=None,
                build=lambda deps: _slow_read,
            ),
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="slow.boom",
                bundle="slow",
                kind="read",
                credential=None,
                build=lambda deps: _slow_boom,
            ),
            ToolSpec(
                max_chars=RENDERING.tool_result_chars,
                name="slow.write",
                bundle="slow",
                kind="write",
                credential=None,
                build=lambda deps: _slow_write,
            ),
        )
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


def _context(metrics: TurnMetrics) -> AgentContext:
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
        metrics=metrics,
        reads=turn_reads(),
    )


def _calling(name: str) -> list[AnyMessage]:
    return [
        HumanMessage("일"),
        AIMessage("", tool_calls=[{"name": name, "args": {"what": "x"}, "id": "c1"}]),
    ]


async def _direct(tool_name: str, metrics: TurnMetrics) -> None:
    """직결 갈래의 도구 노드만 그래프에 올려 돌립니다."""
    catalog = _catalog()
    node = build_branch([_slow_read, _slow_boom], catalog, _rejection, _rejection).graph
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    await graph.compile().ainvoke({"messages": _calling(tool_name)}, context=_context(metrics))


async def _provider(
    tool_name: str,
    approvals: dict[str, ApprovalDecision] | None = None,
    *,
    bundles: tuple[str, ...] = ("slow",),
    guard: Any = allow_all,
    metrics: TurnMetrics | None = None,
) -> TurnMetrics:
    """provider 서브그래프의 실행 노드만 그래프에 올려 돌립니다."""
    catalog = _catalog()
    node = build_tools_node(
        {"work": bundles},
        catalog,
        tool_deps(search=_NoSearch()),
        _rejection,
        guard,
    )
    graph = StateGraph(ProviderState, context_schema=AgentContext, input_schema=ProviderState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    state: ProviderState = {
        "handoff": {"provider": "test", "intent": "work", "task": "일", "tool_call_id": "h1"},
        "provider_messages": _calling(tool_name),
        "provider_approvals": approvals or {},
    }
    turn_metrics = metrics or TurnMetrics(feature=CHAT, run_key="chat-1")
    await graph.compile().ainvoke(state, context=_context(turn_metrics))
    return turn_metrics


async def _rejection() -> str:
    """거절 문구를 받아오는 데도 시간이 듭니다. 그것이 도구 시간에 섞이면 안 됩니다."""
    await asyncio.sleep(WORK)
    return "승인을 받지 못했습니다"


def _tool_ms(metrics: TurnMetrics) -> int:
    return round(metrics.stages.get(TOOL, 0.0) * 1000)


async def test_직결_도구가_터져도_그_구간이_도구_시간에_남는다() -> None:
    """**실패한 도구야말로 얼마나 매달렸는지가 궁금합니다.** `stage()`의 `finally`가 그것을 지킵니다."""
    metrics = TurnMetrics(feature=CHAT, run_key="chat-1")

    await _direct("slow_boom", metrics)

    assert _tool_ms(metrics) >= FLOOR


async def test_provider_도구가_터져도_그_구간이_도구_시간에_남는다() -> None:
    metrics = TurnMetrics(feature=CHAT, run_key="chat-1")

    await _provider("slow_boom", metrics=metrics)

    assert _tool_ms(metrics) >= FLOOR


async def test_provider가_승인된_쓰기를_돌면_도구_시간이_남는다() -> None:
    """거절 쪽 셋이 헛초록이 아닌지를 이 한 줄이 지킵니다."""
    metrics = await _provider("slow_write", {"c1": ApprovalDecision.APPROVED})

    assert _tool_ms(metrics) >= FLOOR


async def test_바인딩에_없는_이름은_도구_시간이_아니다() -> None:
    """intent에 없는 묶음의 도구입니다. 실행까지 못 갑니다."""
    metrics = await _provider("slow_write", bundles=())

    assert TOOL not in metrics.stages


async def test_승인을_못_받은_쓰기는_도구_시간이_아니다() -> None:
    """거절 문구 조회가 도구 시간으로 잡히면 승인 대기 턴이 도구가 느린 턴으로 읽힙니다."""
    metrics = await _provider("slow_write", {})

    assert TOOL not in metrics.stages


async def test_provider_규칙이_막은_호출은_도구_시간이_아니다() -> None:
    def block(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
        time.sleep(WORK)
        return "이 작업에서는 안 됩니다"

    metrics = await _provider("slow_write", {"c1": ApprovalDecision.APPROVED}, guard=block)

    assert TOOL not in metrics.stages


async def test_직결_도구가_성공하면_도구_시간이_남는다() -> None:
    """터진 쪽만 재고 있는 것이 아닌지를 이 한 줄이 지킵니다."""
    metrics = TurnMetrics(feature=CHAT, run_key="chat-1")

    await _direct("slow_read", metrics)

    assert _tool_ms(metrics) >= FLOOR
