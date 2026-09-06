"""오케스트레이터의 모델 호출.

라우터이면서 최종 답을 쓰는 자리입니다. 별도 프리앰블 노드가 없는 이유는, 핸드오프
앞에 흘리는 문장이 그 역할을 하고 도구를 안 부르면 그게 곧 답이기 때문입니다.
"""

import asyncio
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import HistoryLimits, ResolvedProfile
from heymoa.infrastructure.agent.chatbot.context.history import fold_history
from heymoa.infrastructure.agent.chatbot.context.retrievers import Retriever
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import Binding
from heymoa.infrastructure.agent.chatbot.state import (
    MESSAGES,
    READ_NOTES,
    TURN_CONTENT,
    AgentState,
)
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
    call_linked,
    per_run,
    stable,
)
from heymoa.infrastructure.observability import ASSEMBLE, CONTEXT_FETCH, MODEL
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["build_model_node"]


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
                retriever.build_block(runtime.context),
            )
        with metrics.stage(ASSEMBLE):
            tools = binding.visible(runtime.context)
            # 한 번에 여러 도구를 부르게 둡니다. 노트 넷을 읽는 턴이 왕복 넷이 아니라
            # 하나가 됩니다. 되돌리는 조건은
            # `docs/decisions/2026-08-06-parallel-direct-tool-calls.md`에 있습니다.
            bound = model.bind_tools(tools, parallel_tool_calls=True) if tools else model
            # 접은 사본을 넘깁니다. 상태는 그대로 둡니다 — 접는 것을 되돌릴 수
            # 없게 되고, 다음 턴에 더 접을 수도 없습니다.
            messages = fold_history(
                state[MESSAGES], intact_turns=history.intact_turns, max_chars=history.max_chars
            )
        with metrics.stage(MODEL):
            response = await call_linked(
                bound,
                prompt,
                stable(SystemMessage(prompt.text)),
                per_run(SystemMessage(block)),
                messages,
            )
        if not isinstance(response, AIMessage):
            raise TypeError("채팅 모델이 AIMessage를 반환하지 않았습니다")
        metrics.record_usage(response.usage_metadata, response.id)
        # 이 응답이 도구를 부르면 왕복이 하나 더 붙습니다. 호출이 몇 개든 하나입니다.
        if response.tool_calls:
            metrics.count_tool_batch()
        return {
            MESSAGES: [response],
            TURN_CONTENT: state.get(TURN_CONTENT, "") + to_visible_text(response.content),
            # 갈래는 전부 여기로 돌아오므로 이 노드가 마지막입니다. 승인으로 조각나도
            # 앞 조각의 근거는 state 에, 이번 조각의 근거는 context 에 있습니다.
            READ_NOTES: {**state.get(READ_NOTES, {}), **runtime.context.read_notes},
        }

    return call_model
