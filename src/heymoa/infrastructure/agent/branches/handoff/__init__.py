"""핸드오프 갈래. provider 하나로 넘기고 요약을 받아 옵니다.

**자기 서브그래프를 자기가 조립합니다.** 부르는 쪽은 컴파일된 provider 루프만 주고
prep·collect가 있는지 모릅니다.

```
START → prep → <provider 루프> → collect → END
```

셋을 오케스트레이터에 형제 노드로 늘어놓지 않는 이유는 둘입니다. provider가 늘 때
오케스트레이터의 노드가 셋씩 늘고, prep↔collect가 짝이라는 사실이 위상에만 남아서
읽는 사람이 그 짝을 모릅니다.
"""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.branches.handoff import tool
from heymoa.infrastructure.agent.branches.handoff.collect import collect
from heymoa.infrastructure.agent.branches.handoff.prep import build_prep_node
from heymoa.infrastructure.agent.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.providers import ProviderGraph
from heymoa.infrastructure.agent.state import AgentState
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["COLLECT", "branch", "node_name"]

PREP = "prep"
COLLECT = "collect"

type HandoffGraph = CompiledStateGraph[AgentState, AgentContext, AgentState, AgentState]


def node_name(provider: str) -> str:
    return f"handoff_{provider}"


def branch(provider: str, spec: ProviderSpec, provider_graph: ProviderGraph) -> Branch:
    def claims(call: ToolCall) -> bool:
        return call.get("name") == tool.tool_name(provider) and tool.valid(call, spec)

    return Branch(name=node_name(provider), graph=_build(provider, provider_graph), claims=claims)


def _build(provider: str, provider_graph: ProviderGraph) -> HandoffGraph:
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node(PREP, build_prep_node(provider))
    graph.add_node(provider, provider_graph)
    graph.add_node(COLLECT, collect)
    graph.add_edge(START, PREP)
    graph.add_edge(PREP, provider)
    graph.add_edge(provider, COLLECT)
    graph.add_edge(COLLECT, END)
    return graph.compile()
