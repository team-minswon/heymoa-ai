"""탐색 agent 갈래. 위임 호출 하나를 받아 탐색 루프를 돌리고, 발견을 그 호출의 답으로 되돌립니다.

```
prep ──▶ 탐색 루프 ──▶ collect
위임 칸을 첫 메시지로     보고를 항목 단위로 읽어 발견 글로 렌더
```

호출마다 따로 보냅니다(`fan_out`). 한 응답에 탐색 둘을 부르면 서로를 기다리지 않고 함께 돌고, 오케스트레이터는
둘이 다 끝난 뒤 한 번 다시 돕니다. 갈래의 상태는 오케스트레이터와 섞이지 않습니다 — 받는 것은 호출 하나,
돌려주는 것은 발견을 담은 답 하나입니다. 원 도구 결과는 탐색 루프 안에서만 살고 checkpoint 에도 남지 않습니다.

번호표(`AgentContext.references`)는 오케스트레이터와 같은 것을 씁니다. 탐색 agent 의 도구가 매긴 번호가
발견에 실리고, 오케스트레이터가 그 번호를 답의 표식으로 옮깁니다.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from heymoa.application.dto.chat_plan import TodoResult
from heymoa.infrastructure.agent.chatbot.explorers import ExplorerLoop
from heymoa.infrastructure.agent.chatbot.explorers.report import (
    REPORT_TOOL,
    ParsedReport,
    find_report,
    parse_report,
    render_report,
)
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.state import (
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
from heymoa.infrastructure.agent.chatbot.stream.wording import NARRATION
from heymoa.infrastructure.agent.chatbot.tool_output import BOUNDARY_MARK
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.rendering.data_tags import fence, neutralize
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.result import ToolResult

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
"""탐색 갈래 그래프입니다. 내놓는 칸은 위임의 답(`ExplorerOutput`)이거나 할 일의 결과(`TodoOutput`)입니다."""


def node_name(explorer: str) -> str:
    return f"explore_{explorer}"


def build_branch(explorer: str, tool_name: str, label: str, loop: ExplorerLoop) -> Branch:
    """`tool_name` 은 오케스트레이터에게 보이는 위임 도구 이름이고 `label` 은 발견 머리의 이름입니다."""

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
    """원 질문이 비면 맡지 않습니다. 맡아 놓고 안에서 터지면 턴이 통째로 죽습니다."""
    args = call.get("args")
    return isinstance(args, dict) and bool(str(args.get("question", "")).strip())


def build_todo_graph(label: str, loop: ExplorerLoop) -> TodoGraph:
    """할 일 하나를 맡는 탐색입니다. 발견을 호출의 답이 아니라 할 일의 결과(`TODO_RESULTS`)로 돌려줍니다."""
    return _build_graph(TodoOutput, loop, _build_todo_collect(label))


def to_brief(question: object, goal: object, notes: Sequence[str] = ()) -> str:
    """탐색 agent 가 처음 읽는 글입니다. 칸 안의 꺾쇠는 바꿔 옮긴 말이 태그를 만들지 못하게 합니다."""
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
    # 탐색에는 승인 대기가 없어 재개할 일이 없습니다. 원 도구 결과를 checkpoint 에 남기지 않습니다.
    return graph.compile(checkpointer=False)


def _isolate(loop: ExplorerLoop) -> Node:
    """탐색 하나가 예외로 끝나도 턴과 다른 탐색은 잇습니다. 보고가 없는 것으로 다뤄 그 일만 실패가 됩니다."""

    async def run(state: ExplorerState, config: RunnableConfig) -> dict[str, Any]:
        try:
            result: dict[str, Any] = await loop.ainvoke(state, config)
        except GraphBubbleUp:
            raise
        except Exception:  # noqa: BLE001 — 탐색 하나의 실패를 그 일의 실패로 가둡니다.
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
            additional_kwargs={BOUNDARY_MARK: True, NARRATION: _narration(messages)},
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
    """더 찾을 곳이 없다고 한 보고의 못 찾은 하위 질문을 턴에 남깁니다. 웹 검색의 문이 읽습니다."""
    if report.exhausted:
        context.unfound.extend(report.missing)


def _narration(messages: Sequence[Any]) -> list[str]:
    """탐색 agent 가 도구 앞에 쓴 계획 문장입니다. 보고만 부른 응답의 앞 문장은 내부 답이라 뺍니다."""
    return [
        text
        for message in messages
        if isinstance(message, AIMessage)
        and any(call["name"] != REPORT_TOOL for call in message.tool_calls)
        and (text := to_visible_text(message.content).strip())
    ]
