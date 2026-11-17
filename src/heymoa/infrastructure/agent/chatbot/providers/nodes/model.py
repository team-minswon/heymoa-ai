from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.state import (
    HANDOFF,
    PROVIDER_MESSAGES,
    STEPS,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.tool_texts import bindable
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.template import assemble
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
    """intent가 도구 범위를 좁힙니다. 이력이 아니라 `task` 하나만 보고 답합니다."""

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
        # 오케스트레이터와 같은 단계 이름입니다. 나누면 `model_ms`가 턴 전체의 모델
        # 구간을 못 가리킵니다.
        with metrics.stage(MODEL):
            # 실행마다 고정인 자리가 빕니다. provider는 `task` 하나만 보고 이력을 안 봅니다.
            response = await call_linked(
                bound, prompt, *assemble(prompt.text, {}), state.get(PROVIDER_MESSAGES, [])
            )
        metrics.record_usage(response.usage_metadata, response.id)
        # provider의 왕복도 사용자가 기다린 왕복입니다. 오케스트레이터와 같이 셉니다.
        if response.tool_calls:
            metrics.count_tool_batch()
        # `TURN_CONTENT` 를 안 건드립니다. 여기 문장은 계획이지 답이 아니고, 진행 줄로 흘리는 일은
        # `stream/events.py` 가 합니다.
        return {
            PROVIDER_MESSAGES: [response],
            STEPS: state.get(STEPS, 0) + 1,
        }

    return call_model
