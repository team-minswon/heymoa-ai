"""실제 도구 노드의 순서·취소·상태 갱신을 확인합니다."""

import asyncio
from typing import Any, TypedDict

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, ToolRuntime
from langgraph.types import Command

from heymoa.infrastructure.agent.chatbot.graph_state import AgentState
from heymoa.infrastructure.agent.chatbot.tool_output import build_sequential_tools


class _Context(TypedDict):
    label: str


def _graph(node: ToolNode) -> Any:
    graph = StateGraph(AgentState, context_schema=_Context)
    graph.add_node("tools", build_sequential_tools(node, "messages"))
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    return graph.compile()


def _calls(*names: str) -> dict[str, Any]:
    return {
        "messages": [
            AIMessage(
                "",
                tool_calls=[
                    {"name": name, "args": {}, "id": str(i)} for i, name in enumerate(names)
                ],
            )
        ]
    }


async def test_도구가_끝난_뒤_다음_도구를_시작하고_원래_상태와_context를_받는다() -> None:
    events: list[str] = []

    @tool
    async def read(runtime: ToolRuntime[_Context]) -> str:
        """실제 실행 구간을 남깁니다."""
        assert runtime.context == {"label": "turn"}
        assert len(runtime.state["messages"][-1].tool_calls) == 2
        events.append(f"start-{runtime.tool_call_id}")
        await asyncio.sleep(0)
        events.append(f"end-{runtime.tool_call_id}")
        return "본문"

    result = await _graph(ToolNode([read])).ainvoke(
        _calls("read", "read"), context={"label": "turn"}
    )

    assert events == ["start-0", "end-0", "start-1", "end-1"]
    assert [m.tool_call_id for m in result["messages"] if isinstance(m, ToolMessage)] == ["0", "1"]


async def test_취소하면_진행중_도구를_취소하고_다음_도구는_시작하지_않는다() -> None:
    entered, blocked = asyncio.Event(), asyncio.Event()
    events: list[str] = []

    @tool
    async def read(runtime: ToolRuntime) -> str:
        """첫 호출에서 기다립니다."""
        events.append(str(runtime.tool_call_id))
        entered.set()
        await blocked.wait()
        return "본문"

    task = asyncio.create_task(_graph(ToolNode([read])).ainvoke(_calls("read", "read")))
    await asyncio.wait_for(entered.wait(), timeout=2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert events == ["0"]


async def test_Command와_일반_결과를_함께_갱신한다() -> None:
    @tool
    async def record(runtime: ToolRuntime) -> Command[object]:
        """도구 결과와 함께 상태를 갱신합니다."""
        return Command(
            update={
                "read_notes": {"note-1": "회의"},
                "messages": [ToolMessage(content="기록", tool_call_id=str(runtime.tool_call_id))],
            }
        )

    @tool
    async def read() -> str:
        """일반 도구 결과입니다."""
        return "본문"

    result = await _graph(ToolNode([record, read])).ainvoke(_calls("record", "read"))

    assert result["read_notes"] == {"note-1": "회의"}
    assert [m.content for m in result["messages"] if isinstance(m, ToolMessage)] == ["기록", "본문"]
