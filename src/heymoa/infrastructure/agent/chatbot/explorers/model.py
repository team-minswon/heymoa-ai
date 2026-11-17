"""탐색 agent 의 모델 호출. 생각하고 도구를 고르는 자리이자, 끝에 발견을 보고하는 자리입니다.

도구를 반드시 하나 이상 부르게 둡니다(`tool_choice="required"`). 그래서 끝은 늘 보고 도구 호출이고,
발견이 구조화된 모양으로 옵니다. 마지막 걸음(단계 상한이나 연속 실패)에는 보고 도구만 남겨, 상한에 닿아도
찾은 것은 버려지지 않습니다.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage
from langchain_core.tools import BaseTool
from langgraph.runtime import Runtime

from heymoa.application.policies.chat import ExplorerSpec
from heymoa.infrastructure.agent.chatbot.explorers.report import REPORT_TOOL, report_tool
from heymoa.infrastructure.agent.chatbot.explorers.tools import is_unavailable
from heymoa.infrastructure.agent.chatbot.providers.exits import consecutive_failures
from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES, STEPS, ExplorerState
from heymoa.infrastructure.agent.chatbot.tool_texts import bindable
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.template import assemble, slot_names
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
        # 지시문이 부른 지도 절만 싣습니다. 오케스트레이터가 이 턴에 이미 조립해 둔 것을 씁니다.
        sections = {name: context.sections.get(name, "") for name in slot_names(prompt.text)}
        with metrics.stage(MODEL):
            response = await call_linked(bound, prompt, *assemble(prompt.text, sections), messages)
        metrics.record_explorer_usage(response.usage_metadata, response.id)
        if any(call["name"] != REPORT_TOOL for call in response.tool_calls):
            metrics.count_tool_batch()
        return {PROVIDER_MESSAGES: [response], STEPS: steps + 1}

    return explore


def _lasting_failures(messages: Sequence[AnyMessage]) -> int:
    """연속 실패 수입니다. 다시 불러도 안 바뀌는 실패는 빼고 셉니다 — 세면 그 도구가 없는 환경에서
    다른 도구로 찾을 걸음까지 끊겨, 전사를 한 번도 못 읽은 채 보고로 끝납니다."""
    return consecutive_failures([each for each in messages if not is_unavailable(each)])
