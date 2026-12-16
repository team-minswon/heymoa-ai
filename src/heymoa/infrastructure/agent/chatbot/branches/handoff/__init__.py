"""핸드오프 갈래입니다. provider 하나에 넘기고 요약을 받아 옵니다."""

from collections.abc import Mapping

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.branches.handoff import tool
from heymoa.infrastructure.agent.chatbot.branches.handoff.collect import collect_summary
from heymoa.infrastructure.agent.chatbot.branches.handoff.prep import build_prep_node
from heymoa.infrastructure.agent.chatbot.graph_state import AgentState
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.providers import ProviderGraph
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["COLLECT", "build_branch", "node_name"]

PREP = "prep"
COLLECT = "collect"

type HandoffGraph = CompiledStateGraph[AgentState, AgentContext, AgentState, AgentState]


def node_name(provider: str) -> str:
    return f"handoff_{provider}"


def build_branch(
    provider: str,
    spec: ProviderSpec,
    provider_graph: ProviderGraph,
    phrases: Mapping[str, str],
) -> Branch:
    def claims_call(call: ToolCall) -> bool:
        return call.get("name") == tool.tool_name(provider) and tool.is_valid_call(call, spec)

    return Branch(
        name=node_name(provider),
        graph=_build_handoff_graph(provider, provider_graph, phrases),
        claims_call=claims_call,
    )


def _build_handoff_graph(
    provider: str, provider_graph: ProviderGraph, phrases: Mapping[str, str]
) -> HandoffGraph:
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node(PREP, build_prep_node(provider, phrases))
    graph.add_node(provider, provider_graph)
    graph.add_node(COLLECT, collect_summary)
    graph.add_edge(START, PREP)
    graph.add_edge(PREP, provider)
    graph.add_edge(provider, COLLECT)
    graph.add_edge(COLLECT, END)
    return graph.compile()
