"""오케스트레이터 그래프의 위상을 조립합니다."""

from collections.abc import Sequence

from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.policies.chat import HistoryLimits
from heymoa.infrastructure.agent.chatbot.context.retrievers import Retriever
from heymoa.infrastructure.agent.chatbot.graph_state import AgentState
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch
from heymoa.infrastructure.agent.chatbot.orchestrator.model import Pick, build_model_node
from heymoa.infrastructure.agent.chatbot.orchestrator.routing import route, route_map
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["MODEL", "AgentGraph", "OrchestratorGraph", "build_orchestrator_graph"]

MODEL = "orchestrate"

type OrchestratorGraph = StateGraph[AgentState, AgentContext, AgentState, AgentState]
type AgentGraph = CompiledStateGraph[AgentState, AgentContext, AgentState, AgentState]


def build_orchestrator_graph(
    pick: Pick,
    prompts: PromptSource,
    binding: Binding,
    retriever: Retriever,
    history: HistoryLimits,
    branches: Sequence[Branch],
    refusal: Branch,
) -> OrchestratorGraph:
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node(MODEL, build_model_node(pick, prompts, binding, retriever, history))
    graph.add_edge(START, MODEL)
    for each in (*branches, refusal):
        graph.add_node(each.name, each.graph)
        graph.add_edge(each.name, MODEL)
    graph.add_conditional_edges(
        MODEL,
        lambda state: route(state, branches, refusal),
        route_map(branches, refusal),
    )
    return graph
