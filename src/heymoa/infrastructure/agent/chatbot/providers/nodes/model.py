from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.state import (
    HANDOFF,
    PROVIDER_MESSAGES,
    STEPS,
    TURN_CONTENT,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.stream.wording import narration_paragraph
from heymoa.infrastructure.agent.chatbot.tool_texts import bindable
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import ASSEMBLE, CONTEXT_FETCH, MODEL
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps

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
        update: dict[str, Any] = {
            PROVIDER_MESSAGES: [response],
            STEPS: state.get(STEPS, 0) + 1,
        }
        # 도구 앞 계획 문장은 답에 한 문단으로 흘립니다(`stream/events.py`). 승인으로 턴이 끊겨도 재개 조각이
        # 이어 받도록 저장되는 답에도 같은 글을 둡니다. 도구 없이 끝낸 글은 오케스트레이터에게 하는 보고라 안 씁니다.
        if response.tool_calls:
            before = state.get(TURN_CONTENT, "")
            said = narration_paragraph(before, response.content, runtime.context.references)
            if said:
                update[TURN_CONTENT] = before + said
        return update

    return call_model
