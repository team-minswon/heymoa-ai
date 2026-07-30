"""오케스트레이터 그래프. **위상만 있습니다.**

갈래를 목록으로 받습니다. 무슨 갈래가 있는지, 그 갈래 안이 서브그래프인지 노드
하나인지 모릅니다. 그래서 갈래를 늘려도 이 파일이 안 바뀝니다.

```
START → orchestrate ──호출 없음──→ END
             ↑ │
             │ └──→ <갈래 하나> ──┐
             └────────────────────┘
```
"""

from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.policies.chat import HistoryLimits, ResolvedProfile
from heymoa.infrastructure.agent.context.retrievers import Retriever
from heymoa.infrastructure.agent.orchestrator.binding import Binding
from heymoa.infrastructure.agent.orchestrator.branch import Branch
from heymoa.infrastructure.agent.orchestrator.model import build_model_node
from heymoa.infrastructure.agent.orchestrator.routing import route, route_map
from heymoa.infrastructure.agent.state import AgentState
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["MODEL", "AgentGraph", "OrchestratorGraph", "build"]

MODEL = "orchestrate"

type OrchestratorGraph = StateGraph[AgentState, AgentContext, AgentState, AgentState]
type AgentGraph = CompiledStateGraph[AgentState, AgentContext, AgentState, AgentState]


def build(
    profile: ResolvedProfile,
    model: BaseChatModel,
    prompts: PromptSource,
    binding: Binding,
    retriever: Retriever,
    history: HistoryLimits,
    branches: Sequence[Branch],
    refusal: Branch,
) -> OrchestratorGraph:
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node(MODEL, build_model_node(profile, model, prompts, binding, retriever, history))
    graph.add_edge(START, MODEL)
    for each in (*branches, refusal):
        graph.add_node(each.name, each.graph)
        # 갈래는 전부 오케스트레이터로 돌아옵니다. 갈래가 끝을 정하지 않는 이유는
        # 최종 답을 쓰는 자리가 하나여야 하기 때문입니다.
        graph.add_edge(each.name, MODEL)
    graph.add_conditional_edges(
        MODEL,
        lambda state: route(state, branches, refusal),
        route_map(branches, refusal),
    )
    return graph
