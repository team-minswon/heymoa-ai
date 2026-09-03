from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.state import (
    HANDOFF,
    PROVIDER_MESSAGES,
    STEPS,
    ProviderState,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
    call_linked,
    per_run,
    stable,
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
            tools = catalog.build_tools(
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
            # 실행마다 고정인 자리가 빕니다. provider는 `task` 하나만 보고 이력을 안 봅니다.
            response = await call_linked(
                bound,
                prompt,
                stable(SystemMessage(prompt.text)),
                per_run(),
                state.get(PROVIDER_MESSAGES, []),
            )
        if not isinstance(response, AIMessage):
            raise TypeError("채팅 모델이 AIMessage를 반환하지 않았습니다")
        metrics.record_usage(response.usage_metadata, response.id)
        # provider의 왕복도 사용자가 기다린 왕복입니다. 오케스트레이터와 같이 셉니다.
        if response.tool_calls:
            metrics.count_tool_batch()
        # **`TURN_CONTENT` 를 안 건드립니다.** 여기 문장은 계획이지 답이 아니고, 사용자에게
        # 흘리는 일은 `ThinkingDelta` 가 이미 합니다(`stream/events.py` 의 `_flush`).
        # 예전에는 계획도 `TextDelta` 로 나가서 이 줄이 유일한 통로였는데, 채널을 가를 때
        # 스트림만 갈리고 이 줄이 남았습니다 — 그래서 같은 문장이 접이식과 답변 본문에 두 벌
        # 서고, `message_end.content` 를 그대로 저장하는 히스토리에도 남았습니다.
        return {
            PROVIDER_MESSAGES: [response],
            STEPS: state.get(STEPS, 0) + 1,
        }

    return call_model
