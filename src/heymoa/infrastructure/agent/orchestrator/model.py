"""오케스트레이터의 모델 호출.

라우터이면서 최종 답을 쓰는 자리입니다. 별도 프리앰블 노드가 없는 이유는, 핸드오프
앞에 흘리는 문장이 그 역할을 하고 도구를 안 부르면 그게 곧 답이기 때문입니다.
"""

import asyncio
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import HistoryLimits, ResolvedProfile
from heymoa.infrastructure.agent.context.history import fold
from heymoa.infrastructure.agent.context.retrievers import Retriever
from heymoa.infrastructure.agent.orchestrator.binding import Binding
from heymoa.infrastructure.agent.state import MESSAGES, TURN_CONTENT, AgentState
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.observability import ASSEMBLE, CONTEXT_FETCH, MODEL
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["build_model_node"]

type Node = Callable[..., Any]


def build_model_node(
    profile: ResolvedProfile,
    model: BaseChatModel,
    prompts: PromptSource,
    binding: Binding,
    retriever: Retriever,
    history: HistoryLimits,
) -> Node:
    async def call_model(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        metrics = runtime.context.metrics
        with metrics.stage(CONTEXT_FETCH):
            # 둘이 서로를 안 기다립니다. 순차로 두면 왕복 하나가 TTFT에 그대로 붙습니다.
            prompt, block = await asyncio.gather(
                prompts.resolve(profile.spec.orchestrator.prompt),
                retriever.block(runtime.context),
            )
        with metrics.stage(ASSEMBLE):
            tools = binding.visible(runtime.context)
            bound = model.bind_tools(tools, parallel_tool_calls=False) if tools else model
            # 접은 사본을 넘깁니다. 상태는 그대로 둡니다 — 접는 것을 되돌릴 수
            # 없게 되고, 다음 턴에 더 접을 수도 없습니다.
            messages = fold(
                state[MESSAGES], demote_after=history.demote_after, max_chars=history.max_chars
            )
        with metrics.stage(MODEL):
            response = await call_linked(
                bound, prompt, [SystemMessage(prompt.text)], [SystemMessage(block)], messages
            )
        if not isinstance(response, AIMessage):
            raise TypeError("채팅 모델이 AIMessage를 반환하지 않았습니다")
        metrics.record_usage(response.usage_metadata)
        return {
            MESSAGES: [response],
            TURN_CONTENT: state.get(TURN_CONTENT, "") + _text(response),
        }

    return call_model


def _text(message: AIMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(part for part in message.content if isinstance(part, str))
