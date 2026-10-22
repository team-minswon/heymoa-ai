"""오케스트레이터의 모델 호출.

라우터이면서 최종 답을 쓰는 자리입니다. 별도 프리앰블 노드가 없는 이유는, 핸드오프
앞에 흘리는 문장이 그 역할을 하고 도구를 안 부르면 그게 곧 답이기 때문입니다.
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import HistoryLimits, ResolvedProfile
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.citation_marks import strip_marks
from heymoa.infrastructure.agent.chatbot.context.history import fold_history
from heymoa.infrastructure.agent.chatbot.context.retrievers import Retriever
from heymoa.infrastructure.agent.chatbot.context.situation import before_question, situation_block
from heymoa.infrastructure.agent.chatbot.context.sources import context_blocks
from heymoa.infrastructure.agent.chatbot.orchestrator.binding import INTEGRATIONS, Binding
from heymoa.infrastructure.agent.chatbot.orchestrator.repair import Ask, repair_answer
from heymoa.infrastructure.agent.chatbot.state import (
    MESSAGES,
    PLAN,
    READ_NOTES,
    REFERENCES,
    TURN_CONTENT,
    AgentState,
)
from heymoa.infrastructure.agent.chatbot.stream.wording import (
    NARRATION,
    narration_paragraph,
    rename_reference_numbers,
)
from heymoa.infrastructure.agent.chatbot.visible_text import (
    holds_as_plan,
    round_break,
    to_visible_text,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import (
    PerRun,
    PromptSource,
    ResolvedPrompt,
    Stable,
    call_linked,
)
from heymoa.infrastructure.llm.template import Sections, assemble, insert_before_slots
from heymoa.infrastructure.observability import ASSEMBLE, CONTEXT_FETCH, MODEL
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.rendering.plan import SECTION, plan_section
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Pick", "build_model_node"]

type Pick = Callable[[ChatTurn], tuple[ResolvedProfile, BaseChatModel]]
"""턴에 맞는 profile 과 그 오케스트레이터 모델입니다. 그래프는 하나라 턴마다 여기서 고릅니다."""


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
        # 지난 턴(과 승인 앞 조각)이 매긴 번호를 먼저 깝니다. 직결 도구는 늘 이 노드 뒤에
        # 도니 여기서 깔면 도구도 같은 표를 봅니다. checkpoint 를 따로 읽지 않습니다.
        runtime.context.references.merge_state(state.get(REFERENCES))
        with metrics.stage(CONTEXT_FETCH):
            # 둘이 서로를 안 기다립니다. 순차로 두면 왕복 하나가 TTFT에 그대로 붙습니다.
            prompt, sections = await asyncio.gather(
                _instruction(prompts, profile),
                _turn_sections(retriever, binding, runtime.context),
            )
            # 지도가 노트를 먼저 읽게 둔 뒤 부릅니다. 같은 노트는 턴 캐시에서 옵니다.
            extra = await context_blocks(profile, runtime.context, binding.phrases)
        with metrics.stage(ASSEMBLE):
            tools = binding.visible(runtime.context)
            # 한 번에 여러 도구를 부르게 둡니다. 노트 넷을 읽는 턴이 왕복 넷이 아니라
            # 하나가 됩니다. 되돌리는 조건은
            # `docs/decisions/2026-08-06-parallel-direct-tool-calls.md`에 있습니다.
            bound = model.bind_tools(tools, parallel_tool_calls=True) if tools else model
            # 접은 사본을 넘깁니다. 상태는 그대로 둡니다 — 접는 것을 되돌릴 수
            # 없게 되고, 다음 턴에 더 접을 수도 없습니다.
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
            # 프롬프트가 슬롯으로 근거 자리를 정합니다. 슬롯이 없으면 지시 뒤에 순서대로 붙습니다.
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
        # 이 응답이 도구를 부르면 왕복이 하나 더 붙습니다. 호출이 몇 개든 하나입니다.
        if response.tool_calls:
            metrics.count_tool_batch()
        references = runtime.context.references
        before = _with_explorer_narration(
            state.get(TURN_CONTENT, ""), state.get(MESSAGES, []), references
        )
        # 도구를 같이 부른 응답의 글은 계획 문장이라 답에 들지 않습니다. 앞머리 한도를 넘겨 스트림이
        # 이미 답으로 흘린 글은 남깁니다 — 승인으로 턴이 끊기면 재개 조각이 이 값을 이어 받습니다.
        visible = to_visible_text(response.content)
        planned = bool(response.tool_calls) and (
            profile.repair.enabled
            or holds_as_plan(visible, profile.limits.rendering.plan_hold_chars)
        )
        # 저장되는 답은 흘린 답과 같아야 해서 스트림과 같은 순서로 표식을 걷고 번호를 바꿉니다.
        # 도구를 같이 부른 계획 문장은 답에 한 문단으로 섭니다(`stream/events.py` 와 같은 함수).
        if planned:
            content = before + narration_paragraph(before, response.content, references)
        else:
            answer = rename_reference_numbers(strip_marks(visible), references)
            content = before + round_break(before, answer) + answer
        return {
            MESSAGES: [response],
            # 스트림과 같이 표식을 걷은 본문입니다. 표식 있는 전문은 `MESSAGES` 에 남습니다.
            TURN_CONTENT: content,
            # 갈래는 전부 여기로 돌아오므로 이 노드가 마지막입니다. 승인으로 조각나도
            # 앞 조각의 근거는 state 에, 이번 조각의 근거는 context 에 있습니다.
            READ_NOTES: {**state.get(READ_NOTES, {}), **runtime.context.read_notes},
            # 번호표는 대화 단위입니다. 도구가 이 턴에 더한 번호까지 통째로 다시 씁니다.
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
    """처음 답과 같은 접두사로 부릅니다. 고쳐 쓰는 호출도 캐시를 먹고 같은 프롬프트 버전에 붙습니다."""

    async def ask(extra: Sequence[AnyMessage]) -> object:
        return await call_linked(bound, prompt, fixed, shared, [*messages, *extra])

    return ask


def _traced(profile: ResolvedProfile) -> RunnableConfig:
    """추적은 기본 지시문에 잇고, 이 턴에 끼운 안내 절과 profile 은 metadata 로 남깁니다."""
    return {"metadata": {"chat_profile": profile.key, "chat_guide": profile.spec.guide or ""}}


def _joined(*blocks: str) -> str:
    return "\n\n".join(block for block in blocks if block)


async def _instruction(prompts: PromptSource, profile: ResolvedProfile) -> ResolvedPrompt:
    """기본 지시문의 근거 앞에 이 상황의 안내 절을 끼웁니다. 추적은 기본 지시문에 잇습니다."""
    base = prompts.resolve(profile.orchestrator().prompt)
    if profile.spec.guide is None:
        return await base
    resolved, guide = await asyncio.gather(base, prompts.resolve(profile.spec.guide))
    return resolved._replace(text=insert_before_slots(resolved.text, guide.text))


def _plan(state: AgentState, phrases: Mapping[str, str]) -> Sections:
    """이 턴의 계획 절입니다. 할 일마다 결과가 붙어 왕복마다 바뀌므로 담아 두지 않고 매번 그립니다."""
    return {SECTION: fence(SECTION, plan_section(state.get(PLAN, []), phrases))}


async def _turn_sections(retriever: Retriever, binding: Binding, context: AgentContext) -> Sections:
    """이 턴의 근거입니다. 첫 왕복에만 조립하고 뒤 왕복은 담아 둔 것을 씁니다."""
    if not context.sections:
        context.sections.update(await retriever.build_sections(context))
        context.sections[INTEGRATIONS] = binding.integrations(context)
    return context.sections


def _with_explorer_narration(
    before: str, messages: Sequence[AnyMessage], references: ChatReferences
) -> str:
    """지난 응답 뒤에 돌아온 탐색 agent 답의 계획 문장을 저장되는 답에 붙입니다. 스트림도 그 답이 올 때 같은 순서로 흘립니다."""
    # ponytail: 함께 돈 탐색 둘이 모두 계획 문장을 남기고 같은 턴에 승인까지 가면, 스트림 순서(끝난 순)와
    # 이력 순서가 갈릴 수 있습니다. 갈리면 탐색 답을 이력 순서로 흘리게 바꿉니다.
    tail: list[AnyMessage] = []
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            break
        tail.append(message)
    for message in reversed(tail):
        said = (
            message.additional_kwargs.get(NARRATION) if isinstance(message, ToolMessage) else None
        )
        for text in said if isinstance(said, list) else ():
            before += narration_paragraph(before, text, references)
    return before
