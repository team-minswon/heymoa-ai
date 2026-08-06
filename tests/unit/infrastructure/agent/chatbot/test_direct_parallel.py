"""한 메시지에 직결 도구 호출이 여럿 실릴 때 (APP-365).

`bind_tools(..., parallel_tool_calls=True)`가 만드는 모양입니다. 노트 넷을 읽는 턴이
왕복 넷에서 하나가 되는 것이 이 결정의 이득이고, 그 이득은 **한 노드 방문에서 넷이 다
돌 때만** 실재합니다. 하나가 터져서 나머지가 안 돌면 왕복은 그대로인데 답만 얕아집니다.

되돌리는 조건은 `docs/decisions/2026-08-06-parallel-direct-tool-calls.md`에 있습니다.
"""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes
from heymoa.application.interfaces.context import ContextSource
from heymoa.domain.entities.chat import ChatScope, ChatTurn
from heymoa.infrastructure.agent.branches.direct_tools import branch
from heymoa.infrastructure.agent.state import AgentState
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult, failure, success
from heymoa.infrastructure.tools.spec import ToolSpec

ALREADY = "같은 조회를 이미 했습니다"
BROKEN = "터지는 도구입니다"
DOWN = "검색이 잠시 멈췄습니다"


def _tools(runs: list[str]) -> list[BaseTool]:
    """읽기 도구, 늘 실패하는 도구, 예외를 올리는 도구입니다. 부른 것을 `runs`에 남깁니다."""

    @tool("read", response_format="content_and_artifact")
    def read(note_id: str) -> tuple[str, ToolResult]:
        """노트를 읽습니다."""
        runs.append(note_id)
        return success(f"{note_id} 본문")

    @tool("down", response_format="content_and_artifact")
    def down(note_id: str) -> tuple[str, ToolResult]:
        """실패를 결과로 돌려줍니다."""
        runs.append(note_id)
        return failure(DOWN)

    @tool("boom", response_format="content_and_artifact")
    def boom(note_id: str) -> tuple[str, ToolResult]:
        """예외를 올립니다. 경계로 안 감싼 직결 도구가 이렇게 터집니다."""
        runs.append(note_id)
        raise RuntimeError(BROKEN)

    return [read, down, boom]


@tool("placeholder", response_format="content_and_artifact")
def _placeholder() -> tuple[str, ToolResult]:
    """카탈로그는 이름과 상한만 쓰고 이 도구를 안 부릅니다."""
    return success("")


def _catalog() -> ToolCatalog:
    return ToolCatalog(
        tuple(
            ToolSpec(
                name=f"s.{name}",
                bundle="s",
                kind="read",
                credential=None,
                build=lambda _deps: _placeholder,
            )
            for name in ("read", "down", "boom")
        )
    )


class _NoSources(ContextSource):
    async def note(self, note_id: str) -> NoteSnapshot:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        raise AssertionError("이 테스트는 컨텍스트를 안 씁니다")


def _context() -> AgentContext:
    turn = ChatTurn(
        chat_id="chat-1",
        message="노트 넷을 비교해 주세요",
        scope=ChatScope.NOTE,
        workspace_id="ws-1",
        note_id="note-1",
    )
    return AgentContext(
        turn=turn,
        credentials=ToolCredentials({}),
        sources=_NoSources(),
        metrics=TurnMetrics(feature=CHAT, run_key=turn.chat_id),
    )


async def _duplicate() -> str:
    return ALREADY


async def _once(calls: list[tuple[str, str]], runs: list[str]) -> list[AnyMessage]:
    """한 메시지에 실린 호출 전부를 **노드 방문 한 번**으로 돌립니다."""
    node = branch(_tools(runs), _catalog(), _duplicate).graph
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node("tools", node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)

    message = AIMessage(
        "",
        tool_calls=[
            {"name": name, "args": {"note_id": note_id}, "id": f"c{index}"}
            for index, (name, note_id) in enumerate(calls)
        ],
    )
    result: dict[str, Any] = await graph.compile().ainvoke(
        {"messages": [HumanMessage("일"), message]}, context=_context()
    )
    return list(result["messages"])


def _answers(messages: list[AnyMessage]) -> list[ToolMessage]:
    return [each for each in messages if isinstance(each, ToolMessage)]


async def test_한_메시지의_직결_도구_둘이_한_왕복에_다_돈다() -> None:
    """왕복 넷이 하나가 되는 것이 이 결정의 이득 전부입니다."""
    runs: list[str] = []

    await _once([("read", "n1"), ("read", "n2")], runs)

    assert sorted(runs) == ["n1", "n2"]


async def test_한_메시지의_호출_넷에_답이_넷_남는다() -> None:
    """하나라도 답이 비면 다음 모델 호출이 400으로 죽습니다."""
    runs: list[str] = []

    messages = await _once([("read", f"n{n}") for n in range(4)], runs)

    assert [answer.tool_call_id for answer in _answers(messages)] == ["c0", "c1", "c2", "c3"]


async def test_하나가_실패해도_나머지_도구가_돈다() -> None:
    """실패한 하나가 나머지를 끊으면 병렬로 묶은 이득이 통째로 사라집니다."""
    runs: list[str] = []

    await _once([("down", "n1"), ("read", "n2")], runs)

    assert "n2" in runs


async def test_하나가_실패해도_모든_호출에_답이_남는다() -> None:
    runs: list[str] = []

    messages = await _once([("down", "n1"), ("read", "n2")], runs)

    assert len(_answers(messages)) == 2


async def test_실패한_호출의_답은_실패로_표시된다() -> None:
    """성공으로 표시하면 모델이 없는 근거를 읽은 것으로 답합니다."""
    runs: list[str] = []

    messages = await _once([("down", "n1"), ("read", "n2")], runs)
    broken = next(answer for answer in _answers(messages) if answer.tool_call_id == "c0")

    assert broken.status == "error"


async def test_실패한_호출은_지문에_안_남아_다시_돌_수_있다() -> None:
    """실패한 것은 반복이 아니라 재시도입니다. 병렬 자리에서도 같은 규칙이어야 합니다."""
    runs: list[str] = []

    await _once([("down", "n1"), ("down", "n1")], runs)

    assert runs == ["n1", "n1"]


@pytest.mark.xfail(
    strict=True,
    reason="직결 도구는 `external_tool` 경계 밖이라 예외가 그대로 올라가고, 병렬을 켜면서"
    " 그 폭발 반경이 호출 하나에서 그 메시지의 전부로 넓어졌습니다. 고치면 XPASS로"
    " 빨개지니 그때 이 마커를 지웁니다.",
)
async def test_하나가_예외를_올려도_나머지_호출의_결과가_남는다() -> None:
    """`transcripts_search`가 검색 백엔드 타임아웃으로 터지면 같이 부른 `notes_read` 넷의
    결과까지 통째로 사라집니다. 병렬 전에는 잃는 것이 그 호출 하나였습니다."""
    runs: list[str] = []

    messages = await _once([("boom", "n1"), ("read", "n2")], runs)

    assert len(_answers(messages)) == 2
