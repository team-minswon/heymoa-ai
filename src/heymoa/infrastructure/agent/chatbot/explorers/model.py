"""탐색 agent 의 모델 호출입니다. 도구를 고르고 끝에 발견을 보고합니다."""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage
from langchain_core.tools import BaseTool
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ExplorerSpec
from heymoa.infrastructure.agent.chatbot.explorers.report import REPORT_TOOL, report_tool
from heymoa.infrastructure.agent.chatbot.explorers.tools import is_unavailable
from heymoa.infrastructure.agent.chatbot.graph_state import PROVIDER_MESSAGES, STEPS, ExplorerState
from heymoa.infrastructure.agent.chatbot.providers.exits import consecutive_failures
from heymoa.infrastructure.agent.chatbot.tool_texts import bindable
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts.source import PromptSource, call_linked
from heymoa.infrastructure.llm.prompts.template import assemble, slot_names
from heymoa.infrastructure.observability import CONTEXT_FETCH, MODEL
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["build_model_node"]


def build_model_node(
    spec: ExplorerSpec,
    model: BaseChatModel,
    prompts: PromptSource,
    tools: list[BaseTool],
    phrases: Mapping[str, str],
) -> Node:
    report = report_tool()
    final_tools = bindable([report], phrases)
    every_tool = bindable([*tools, report], phrases)

    async def explore(state: ExplorerState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
        context = runtime.context
        metrics = context.metrics
        with metrics.stage(CONTEXT_FETCH):
            prompt = await prompts.resolve(spec.prompt)
        messages = state.get(PROVIDER_MESSAGES, [])
        steps = state.get(STEPS, 0)
        final = steps + 1 >= spec.max_steps or _lasting_failures(messages) >= spec.max_failures
        bound = (
            model.bind_tools(final_tools, tool_choice=REPORT_TOOL)
            if final
            else model.bind_tools(every_tool, tool_choice="required", parallel_tool_calls=True)
        )
        sections = {name: context.sections.get(name, "") for name in slot_names(prompt.text)}
        with metrics.stage(MODEL):
            response = await call_linked(bound, prompt, *assemble(prompt.text, sections), messages)
        metrics.record_explorer_usage(response.usage_metadata, response.id)
        if any(call["name"] != REPORT_TOOL for call in response.tool_calls):
            metrics.count_tool_batch()
        return {PROVIDER_MESSAGES: [response], STEPS: steps + 1}

    return explore


def _lasting_failures(messages: Sequence[AnyMessage]) -> int:
    """다시 불러도 안 바뀌는 실패를 빼고 연속 실패 수를 셉니다."""
    return consecutive_failures([each for each in messages if not is_unavailable(each)])
