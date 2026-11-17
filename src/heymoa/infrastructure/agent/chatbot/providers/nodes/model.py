from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.graph_state import (
    HANDOFF,
    PROVIDER_MESSAGES,
    STEPS,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.tool_texts import bindable
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts.source import PromptSource, call_linked
from heymoa.infrastructure.llm.prompts.template import assemble
from heymoa.infrastructure.observability import ASSEMBLE, CONTEXT_FETCH, MODEL
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["build_model_node"]


def build_model_node(
    spec: ProviderSpec,
    model: BaseChatModel,
    prompts: PromptSource,
    catalog: ToolCatalog,
    deps: ToolDeps,
) -> Node:
    """provider 의 모델 노드를 만듭니다. intent 로 도구 범위를 좁히고 `task` 하나만 보고 답합니다."""

    async def call_model(state: ProviderState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        metrics = runtime.context.metrics
        intent = state[HANDOFF]["intent"]
        with metrics.stage(ASSEMBLE):
            tools = catalog.build_tools(
                spec.intents[intent].tools,
                deps,
                integrations=runtime.context.credentials.values,
            )
        with metrics.stage(CONTEXT_FETCH):
            prompt = await prompts.resolve(spec.prompt)
        bound = model.bind_tools(bindable(tools, deps.phrases), parallel_tool_calls=False)
        with metrics.stage(MODEL):
            response = await call_linked(
                bound, prompt, *assemble(prompt.text, {}), state.get(PROVIDER_MESSAGES, [])
            )
        metrics.record_usage(response.usage_metadata, response.id)
        if response.tool_calls:
            metrics.count_tool_batch()
        return {
            PROVIDER_MESSAGES: [response],
            STEPS: state.get(STEPS, 0) + 1,
        }

    return call_model
