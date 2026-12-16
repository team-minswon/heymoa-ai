"""오케스트레이터의 모델 호출입니다. 라우터이면서 최종 답을 씁니다."""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import HistoryLimits, ResolvedProfile
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.citation_marks import strip_marks
from heymoa.infrastructure.agent.chatbot.context.history import fold_history
from heymoa.infrastructure.agent.chatbot.context.retrievers import Retriever
from heymoa.infrastructure.agent.chatbot.context.situation import before_question, situation_block
from heymoa.infrastructure.agent.chatbot.context.sources import context_blocks
from heymoa.infrastructure.agent.chatbot.graph_state import (
    MESSAGES,
    PLAN,
    READ_NOTES,
    REFERENCES,
    TURN_CONTENT,
    AgentState,
)
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import INTEGRATIONS, Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.repair import Ask, repair_answer
from heymoa.infrastructure.agent.chatbot.stream.wording import (
    rename_reference_numbers,
)
from heymoa.infrastructure.agent.chatbot.visible_text import (
    holds_as_plan,
    round_break,
    to_visible_text,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts.source import (
    PerRun,
    PromptSource,
    ResolvedPrompt,
    Stable,
    call_linked,
)
from heymoa.infrastructure.llm.prompts.template import Sections, assemble, insert_before_slots
from heymoa.infrastructure.observability import ASSEMBLE, CONTEXT_FETCH, MODEL
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.rendering.plan import SECTION, plan_section
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["Pick", "build_model_node"]

type Pick = Callable[[ChatTurn], tuple[ResolvedProfile, BaseChatModel]]
"""턴에 맞는 profile 과 그 오케스트레이터 모델을 고릅니다."""


def build_model_node(
    pick: Pick,
    prompts: PromptSource,
    binding: Binding,
    retriever: Retriever,
    history: HistoryLimits,
) -> Node:
    async def call_model(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        metrics = runtime.context.metrics
        profile, model = pick(runtime.context.turn)
        runtime.context.references.merge_state(state.get(REFERENCES))
        with metrics.stage(CONTEXT_FETCH):
            prompt, sections = await asyncio.gather(
                _instruction(prompts, profile),
                _turn_sections(retriever, binding, runtime.context),
            )
            extra = await context_blocks(profile, runtime.context, binding.phrases)
        with metrics.stage(ASSEMBLE):
            tools = binding.visible(runtime.context)
            bound = model.bind_tools(tools, parallel_tool_calls=True) if tools else model
            messages = before_question(
                fold_history(
                    state[MESSAGES],
                    intact_turns=history.intact_turns,
                    max_chars=history.max_chars,
                    phrases=binding.phrases,
                ),
                _joined(
                    situation_block(
                        runtime.context.turn, runtime.context.references, binding.phrases
                    ),
                    extra,
                ),
            )
        with metrics.stage(MODEL):
            fixed, shared = assemble(prompt.text, {**sections, **_plan(state, binding.phrases)})
            response = await call_linked(
                bound, prompt, fixed, shared, messages, config=_traced(profile)
            )
        metrics.record_usage(response.usage_metadata, response.id)
        response = await repair_answer(
            response,
            profile.repair,
            _asker(bound, prompt, fixed, shared, messages),
            prompts,
            runtime.context,
        )
        if response.tool_calls:
            metrics.count_tool_batch()
        references = runtime.context.references
        before = state.get(TURN_CONTENT, "")
        visible = to_visible_text(response.content)
        planned = bool(response.tool_calls) and (
            profile.repair.enabled
            or holds_as_plan(visible, profile.limits.rendering.plan_hold_chars)
        )
        answer = "" if planned else rename_reference_numbers(strip_marks(visible), references)
        content = before + round_break(before, answer) + answer
        return {
            MESSAGES: [response],
            TURN_CONTENT: content,
            READ_NOTES: {**state.get(READ_NOTES, {}), **runtime.context.read_notes},
            REFERENCES: runtime.context.references.to_state(),
        }

    return call_model


def _asker(
    bound: Runnable[Any, Any],
    prompt: ResolvedPrompt,
    fixed: Stable,
    shared: PerRun,
    messages: Sequence[AnyMessage],
) -> Ask:
    """처음 답과 같은 접두사로 고쳐 쓰는 호출을 만듭니다."""

    async def ask(extra: Sequence[AnyMessage]) -> object:
        return await call_linked(bound, prompt, fixed, shared, [*messages, *extra])

    return ask


def _traced(profile: ResolvedProfile) -> RunnableConfig:
    """추적을 기본 지시문에 잇고, 이 턴에 끼운 안내 절과 profile 은 metadata 로 남깁니다."""
    return {"metadata": {"chat_profile": profile.key, "chat_guide": profile.spec.guide or ""}}


def _joined(*blocks: str) -> str:
    return "\n\n".join(block for block in blocks if block)


async def _instruction(prompts: PromptSource, profile: ResolvedProfile) -> ResolvedPrompt:
    """기본 지시문의 근거 앞에 이 상황의 안내 절을 끼웁니다."""
    base = prompts.resolve(profile.orchestrator().prompt)
    if profile.spec.guide is None:
        return await base
    resolved, guide = await asyncio.gather(base, prompts.resolve(profile.spec.guide))
    return resolved._replace(text=insert_before_slots(resolved.text, guide.text))


def _plan(state: AgentState, phrases: Mapping[str, str]) -> Sections:
    """이 턴의 계획 절을 그립니다."""
    return {SECTION: fence(SECTION, plan_section(state.get(PLAN, []), phrases))}


async def _turn_sections(retriever: Retriever, binding: Binding, context: AgentContext) -> Sections:
    """이 턴의 근거를 돌려줍니다. 첫 왕복에만 조립하고 뒤 왕복은 담아 둔 것을 씁니다."""
    if not context.sections:
        context.sections.update(await retriever.build_sections(context))
        context.sections[INTEGRATIONS] = binding.integrations(context)
    return context.sections
