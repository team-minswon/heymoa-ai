"""하위 agent 의 공통 골격입니다. 탈출 지점이 있는 루프입니다."""

from collections.abc import Awaitable, Callable

from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.graph_state import ProviderState
from heymoa.infrastructure.agent.chatbot.providers.guards import Guard
from heymoa.infrastructure.agent.chatbot.providers.nodes import routing, summary
from heymoa.infrastructure.agent.chatbot.providers.nodes.approval import build_approval_node
from heymoa.infrastructure.agent.chatbot.providers.nodes.model import build_model_node
from heymoa.infrastructure.agent.chatbot.providers.nodes.prepare import build_prepare_node
from heymoa.infrastructure.agent.chatbot.providers.nodes.tools import build_tools_node
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["ProviderGraph", "build_provider_loop"]

type ProviderGraph = CompiledStateGraph[ProviderState, AgentContext, ProviderState, ProviderState]


def build_provider_loop(
    spec: ProviderSpec,
    model: BaseChatModel,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
    rejection: Callable[[], Awaitable[str]],
    guard: Guard,
) -> ProviderGraph:
    bundles = {intent: value.tools for intent, value in spec.intents.items()}
    graph = StateGraph(ProviderState, context_schema=AgentContext, input_schema=ProviderState)
    graph.add_node(routing.MODEL, build_model_node(spec, model, prompts, catalog, deps))
    graph.add_node(routing.PREPARE, build_prepare_node(catalog, deps))
    graph.add_node(routing.APPROVAL, build_approval_node(catalog))
    graph.add_node(routing.TOOLS, build_tools_node(bundles, catalog, deps, rejection, guard))
    graph.add_node(routing.FINISH, summary.summarize_finish)
    graph.add_node(routing.STOP, summary.build_stop_node(spec.max_failures))
    graph.add_edge(START, routing.MODEL)
    graph.add_conditional_edges(
        routing.MODEL,
        lambda state: routing.after_model(state, catalog.is_write),
        routing.AFTER_MODEL,
    )
    graph.add_edge(routing.PREPARE, routing.APPROVAL)
    graph.add_edge(routing.APPROVAL, routing.TOOLS)
    graph.add_conditional_edges(
        routing.TOOLS,
        lambda state: routing.after_tools(state, spec),
        routing.AFTER_TOOLS,
    )
    graph.add_edge(routing.FINISH, END)
    graph.add_edge(routing.STOP, END)
    return graph.compile()
