"""탐색 agent 의 루프입니다. 생각 → 도구 → 관찰을 보고할 때까지 되풀이합니다.

```
explore ─┬─ 조회를 불렀다 ──────────────▶ tools ──▶ explore
         ├─ 보고했고 못 찾은 것이 남았다 ─▶ retry ──▶ explore   (max_reports 안에서)
         └─ 보고했다 · 도구를 안 불렀다 ──▶ 끝
```

끝을 정하는 것은 모델의 보고이고, 코드는 상한만 겁니다. 못 찾은 하위 질문이 남은 보고를 한 번 더 찾게
돌려보내는 것도 모델이 「더 찾을 곳이 없다」(`exhausted`)고 하지 않았을 때만입니다.
"""

from collections.abc import Awaitable, Callable, Hashable, Mapping
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.policies.chat import ExplorerSpec
from heymoa.infrastructure.agent.chatbot.explorers.model import build_model_node
from heymoa.infrastructure.agent.chatbot.explorers.report import REPORT_TOOL, find_report
from heymoa.infrastructure.agent.chatbot.explorers.tools import build_tools_node
from heymoa.infrastructure.agent.chatbot.state import (
    PROVIDER_MESSAGES,
    REPORTS,
    STEPS,
    ExplorerState,
)
from heymoa.infrastructure.agent.chatbot.tool_output import refuse_call
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.rendering.data_tags import neutralize
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["MODEL", "ExplorerLoop", "build_explorer_loop"]

MODEL = "explore"
"""모델 노드 이름입니다. 스트림이 이 노드의 계획 문장을 단계 줄로 흘립니다."""
TOOLS = "tools"
RETRY = "retry"

NOT_RUN = "보고와 함께 부른 조회는 실행하지 않았습니다. 필요하면 다시 부릅니다."

type ExplorerLoop = CompiledStateGraph[ExplorerState, AgentContext, ExplorerState, ExplorerState]
type Reply = Callable[[], Awaitable[str]]


def build_explorer_loop(
    spec: ExplorerSpec,
    model: BaseChatModel,
    prompts: PromptSource,
    tools: list[BaseTool],
    catalog: ToolCatalog,
    replies: tuple[Reply, Reply],
    phrases: Mapping[str, str] | None = None,
) -> ExplorerLoop:
    """`replies` 는 (같은 조회를 다시 부른 호출에 답할 본문, 못 찾은 것이 남은 보고에 답할 본문)입니다.

    `phrases` 는 도구 설명을 바꿔 끼울 그 언어의 문구입니다. 비면 한국어 본문 그대로입니다.
    """
    duplicate, retry = replies
    graph = StateGraph(ExplorerState, context_schema=AgentContext)
    graph.add_node(MODEL, build_model_node(spec, model, prompts, tools, phrases or {}))
    graph.add_node(TOOLS, build_tools_node(tools, catalog, duplicate, spec.max_hop_depth))
    graph.add_node(RETRY, _build_retry_node(retry))
    graph.add_edge(START, MODEL)
    routes: dict[Hashable, str] = {TOOLS: TOOLS, RETRY: RETRY, END: END}
    graph.add_conditional_edges(MODEL, lambda state: after_explore(state, spec), routes)
    graph.add_edge(TOOLS, MODEL)
    graph.add_edge(RETRY, MODEL)
    return graph.compile(checkpointer=False)


def after_explore(state: ExplorerState, spec: ExplorerSpec) -> str:
    """보고가 없으면 조회를 돌리고, 보고했으면 끝내거나 못 찾은 것을 한 번 더 찾게 돌려보냅니다."""
    last = state[PROVIDER_MESSAGES][-1]
    if not isinstance(last, AIMessage) or not last.tool_calls:
        return END
    report = find_report(last)
    if report is None:
        return TOOLS
    return RETRY if _should_retry(report, state, spec) else END


def _should_retry(report: Mapping[str, Any], state: ExplorerState, spec: ExplorerSpec) -> bool:
    missing = report.get("missing")
    has_missing = isinstance(missing, list) and any(str(each).strip() for each in missing)
    room = state.get(STEPS, 0) + 1 < spec.max_steps
    again = state.get(REPORTS, 0) + 1 < spec.max_reports
    return has_missing and report.get("exhausted") is not True and room and again


def _build_retry_node(retry: Reply) -> Node:
    async def send_back(state: ExplorerState) -> dict[str, Any]:
        """보고에 못 찾은 것이 남았다고 답하고, 함께 부른 조회에는 실행하지 않았다고 답합니다."""
        last = state[PROVIDER_MESSAGES][-1]
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        report = find_report(last) or {}
        asked = "\n".join(f"- {neutralize(str(each))}" for each in report.get("missing") or [])
        body = f"{(await retry()).rstrip()}\n못 찾은 하위 질문:\n{asked}"
        answers = [
            refuse_call(call, body) if call["name"] == REPORT_TOOL else refuse_call(call, NOT_RUN)
            for call in calls
        ]
        return {PROVIDER_MESSAGES: answers, REPORTS: state.get(REPORTS, 0) + 1}

    return send_back
