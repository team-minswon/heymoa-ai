from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.state import (
    HANDOFF,
    PROVIDER_MESSAGES,
    STEPS,
    TURN_CONTENT,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.text import text_of
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
    call_linked,
    grounding,
    instructions,
)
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
            tools = catalog.build(
                spec.intents[intent].tools,
                deps,
                integrations=runtime.context.credentials.values,
            )
        with metrics.stage(CONTEXT_FETCH):
            prompt = await prompts.resolve(spec.prompt)
        bound = model.bind_tools(tools, parallel_tool_calls=False)
        # 오케스트레이터와 같은 단계 이름입니다. 나누면 `model_ms`가 턴 전체의 모델
        # 구간을 못 가리킵니다.
        with metrics.stage(MODEL):
            # 근거가 없습니다. provider는 `task` 하나만 보고 이력을 안 봅니다.
            response = await call_linked(
                bound,
                prompt,
                instructions(SystemMessage(prompt.text)),
                grounding(),
                state.get(PROVIDER_MESSAGES, []),
            )
        if not isinstance(response, AIMessage):
            raise TypeError("채팅 모델이 AIMessage를 반환하지 않았습니다")
        metrics.record_usage(response.usage_metadata)
        # provider의 왕복도 사용자가 기다린 왕복입니다. 오케스트레이터와 같이 셉니다.
        if response.tool_calls:
            metrics.count_tool_batch()
        # 도구를 부를 때의 계획 문장만 사용자에게 흘립니다. 마지막 답은 오케스트레이터가
        # 다시 쓰므로 여기서 흘리면 같은 말이 두 번 나갑니다.
        content = text_of(response.content) if response.tool_calls else ""
        return {
            PROVIDER_MESSAGES: [response],
            STEPS: state.get(STEPS, 0) + 1,
            TURN_CONTENT: state.get(TURN_CONTENT, "") + content,
        }

    return call_model
