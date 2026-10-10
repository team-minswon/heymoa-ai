"""루프의 다음 노드. 판정은 `exits`가 갖고 여기는 이름만 고릅니다."""

from collections.abc import Callable, Hashable

from langchain_core.messages import AIMessage

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.providers import exits
from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES, STEPS, ProviderState

__all__ = [
    "AFTER_MODEL",
    "AFTER_TOOLS",
    "APPROVAL",
    "FINISH",
    "MODEL",
    "PREPARE",
    "STOP",
    "TOOLS",
    "after_model",
    "after_tools",
]

MODEL = "model"
PREPARE = "prepare"
APPROVAL = "approval"
TOOLS = "tools"
FINISH = "finish"
STOP = "stop"

AFTER_MODEL: dict[Hashable, str] = {PREPARE: PREPARE, TOOLS: TOOLS, FINISH: FINISH, STOP: STOP}
AFTER_TOOLS: dict[Hashable, str] = {MODEL: MODEL, STOP: STOP}


def after_model(state: ProviderState, is_write: Callable[[str], bool]) -> str:
    messages = state[PROVIDER_MESSAGES]
    last = messages[-1]
    calls = last.tool_calls if isinstance(last, AIMessage) else []
    if not calls:
        return FINISH
    if exits.is_repeating(messages):
        return STOP
    return PREPARE if any(is_write(call["name"]) for call in calls) else TOOLS


def after_tools(state: ProviderState, spec: ProviderSpec) -> str:
    messages = state[PROVIDER_MESSAGES]
    if exits.consecutive_failures(messages) >= spec.max_failures:
        return STOP
    return STOP if state.get(STEPS, 0) >= spec.max_steps else MODEL
