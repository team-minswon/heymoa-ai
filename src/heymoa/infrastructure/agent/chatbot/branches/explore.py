"""탐색 agent 갈래입니다. 위임 호출 하나를 받아 탐색 루프를 돌리고 발견을 그 호출의 답으로 돌려줍니다."""

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from heymoa.application.dto.chat_plan import TodoResult
from heymoa.infrastructure.agent.chatbot.explorers import ExplorerLoop
from heymoa.infrastructure.agent.chatbot.explorers.report import (
    ParsedReport,
    find_report,
    parse_report,
    render_report,
)
from heymoa.infrastructure.agent.chatbot.graph_state import (
    HANDOFF,
    MESSAGES,
    PROVIDER_MESSAGES,
    REPORTS,
    STEPS,
    TODO_RESULTS,
    ExplorerInput,
    ExplorerOutput,
    ExplorerState,
    Handoff,
    TodoOutput,
)
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.tool_output import BOUNDARY_MARK
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.rendering.data_tags import fence, neutralize
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["NO_REPORT", "TodoGraph", "build_branch", "build_todo_graph", "node_name", "to_brief"]

_LOGGER = logging.getLogger(__name__)

PREP = "prep"
LOOP = "loop"
COLLECT = "collect"

NO_REPORT = (
    "# {label} 결과\n탐색 agent 가 발견을 보고하지 못했습니다. 이 탐색으로 확인한 것은 없는 것으로 다루고, "
    "확인하지 못했다고 밝히거나 목표를 좁혀 다시 맡깁니다."
)

type TodoGraph = CompiledStateGraph[ExplorerState, AgentContext, ExplorerInput, Any]
"""탐색 갈래 그래프입니다. 위임의 답(`ExplorerOutput`)이나 할 일의 결과(`TodoOutput`)를 내놓습니다."""


def node_name(explorer: str) -> str:
    return f"explore_{explorer}"


def build_branch(explorer: str, tool_name: str, label: str, loop: ExplorerLoop) -> Branch:
    """탐색 agent 갈래를 만듭니다.

    Args:
        tool_name: 오케스트레이터에게 보이는 위임 도구 이름입니다.
        label: 발견 머리에 붙는 이름입니다.
    """

    def claims_call(call: ToolCall) -> bool:
        return call.get("name") == tool_name and is_valid_call(call)

    def fan_out(call: ToolCall) -> Mapping[str, Any]:
        args = call["args"]
        handoff: Handoff = {
            "provider": explorer,
            "intent": "",
            "task": to_brief(args.get("question"), args.get("goal"), _notes(args)),
            "tool_call_id": str(call["id"]),
            "notes": _notes(args),
        }
        return {HANDOFF: handoff}

    return Branch(
        name=node_name(explorer),
        graph=_build_graph(ExplorerOutput, loop, _build_collect_node(tool_name, label)),
        claims_call=claims_call,
        fan_out=fan_out,
    )


def is_valid_call(call: ToolCall) -> bool:
    """원 질문이 있는 호출만 맡습니다."""
    args = call.get("args")
    return isinstance(args, dict) and bool(str(args.get("question", "")).strip())


def build_todo_graph(label: str, loop: ExplorerLoop) -> TodoGraph:
    """할 일 하나를 맡는 탐색입니다. 발견을 할 일의 결과(`TODO_RESULTS`)로 돌려줍니다."""
    return _build_graph(TodoOutput, loop, _build_todo_collect(label))


def to_brief(question: object, goal: object, notes: Sequence[str] = ()) -> str:
    """탐색 agent 가 처음 읽는 글을 만듭니다. 칸 안의 꺾쇠는 바꿔 씁니다."""
    sections = [("질문", question), ("찾을 것", goal), ("좁힐 회의", ", ".join(notes))]
    return "\n\n".join(
        f"## {label}\n{neutralize(text)}"
        for label, value in sections
        if (text := str(value or "").strip())
    )


def _notes(args: Mapping[str, Any]) -> list[str]:
    notes = args.get("notes")
    return [str(each) for each in notes if str(each).strip()] if isinstance(notes, list) else []


def _build_graph(
    output: type[ExplorerOutput | TodoOutput], loop: ExplorerLoop, collect: Node
) -> TodoGraph:
    graph = StateGraph(
        ExplorerState,
        context_schema=AgentContext,
        input_schema=ExplorerInput,
        output_schema=output,
    )
    graph.add_node(PREP, _prep)
    graph.add_node(LOOP, _isolate(loop))
    graph.add_node(COLLECT, collect)
    graph.add_edge(START, PREP)
    graph.add_edge(PREP, LOOP)
    graph.add_edge(LOOP, COLLECT)
    graph.add_edge(COLLECT, END)
    return graph.compile(checkpointer=False)


def _isolate(loop: ExplorerLoop) -> Node:
    """탐색 하나가 예외로 끝나면 보고가 없는 것으로 다룹니다."""

    async def run(state: ExplorerState, config: RunnableConfig) -> dict[str, Any]:
        try:
            result: dict[str, Any] = await loop.ainvoke(state, config)
        except GraphBubbleUp:
            raise
        except Exception:  # noqa: BLE001
            _LOGGER.exception("탐색 agent 가 보고 없이 끝났습니다")
            return {}
        return result

    return run


def _prep(state: ExplorerState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    runtime.context.metrics.count_delegation()
    return {
        PROVIDER_MESSAGES: [HumanMessage(state[HANDOFF]["task"])],
        STEPS: 0,
        REPORTS: 0,
    }


def _build_collect_node(tool_name: str, label: str) -> Node:
    def collect(state: ExplorerState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        """마지막 보고를 항목 단위로 읽어 발견 글로 옮깁니다. 보고가 없으면 확인한 것이 없다고 답합니다."""
        messages = state.get(PROVIDER_MESSAGES, [])
        report = find_report(messages[-1]) if messages else None
        found, missed, outcome = 0, 0, ""
        text = NO_REPORT.format(label=label)
        if report is not None:
            parsed = parse_report(report, runtime.context.references)
            runtime.context.metrics.count_dropped_findings(parsed.dropped)
            _record_unfound(runtime.context, parsed)
            text = render_report(label, parsed)
            found, missed, outcome = len(parsed.findings), len(parsed.missing), parsed.headline
        content = fence(tool_name, text)
        answer = ToolMessage(
            content=content,
            tool_call_id=state[HANDOFF]["tool_call_id"],
            name=tool_name,
            artifact=ToolResult(text=content, found=found, missed=missed, outcome=outcome),
            additional_kwargs={BOUNDARY_MARK: True},
        )
        return {MESSAGES: [answer]}

    return collect


def _build_todo_collect(label: str) -> Node:
    def collect(state: ExplorerState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        """마지막 보고의 발견 줄을 할 일에 붙입니다. 보고가 없으면 그 할 일은 실패입니다."""
        messages = state.get(PROVIDER_MESSAGES, [])
        report = find_report(messages[-1]) if messages else None
        todo = state[HANDOFF]["tool_call_id"]
        if report is None:
            return {TODO_RESULTS: [TodoResult(id=todo, status="failed", finding="")]}
        parsed = parse_report(report, runtime.context.references)
        runtime.context.metrics.count_dropped_findings(parsed.dropped)
        _record_unfound(runtime.context, parsed)
        finding = "\n".join(render_report(label, parsed).splitlines()[1:])
        result = TodoResult(id=todo, status="done", finding=finding, outcome=parsed.headline)
        return {TODO_RESULTS: [result]}

    return collect


def _record_unfound(context: AgentContext, report: ParsedReport) -> None:
    """더 찾을 곳이 없다고 한 보고의 못 찾은 하위 질문을 턴에 남깁니다."""
    if report.exhausted:
        context.unfound.extend(report.missing)
