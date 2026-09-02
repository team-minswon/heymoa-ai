"""다음 갈래를 고릅니다. **갈래 이름이 여기 하나도 없습니다.**

판정은 각 갈래의 `claims`가 갖고, 여기는 "누가 맡나"만 묻습니다. 갈래를 늘려도 이
파일이 안 바뀌는 것이 요점입니다.
"""

from collections.abc import Hashable, Sequence

from langchain_core.messages import AIMessage
from langgraph.graph import END

from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, AgentState

__all__ = ["route", "route_map"]


def route(state: AgentState, branches: Sequence[Branch], refusal: Branch) -> str:
    """호출이 없으면 그게 답입니다. 하나의 갈래가 전부를 맡을 때만 그리로 보냅니다.

    섞인 호출을 쪼개서 보내지 않습니다. 한 갈래가 답하지 않은 `tool_call`이 남으면
    다음 모델 호출이 400으로 죽어서, 섞였으면 통째로 거절 갈래가 답합니다.
    """
    calls = _calls(state)
    if not calls:
        return END
    owners = {_owner(call, branches) for call in calls}
    if len(owners) == 1 and None not in owners:
        return next(iter(owners)) or refusal.name
    return refusal.name


def route_map(branches: Sequence[Branch], refusal: Branch) -> dict[Hashable, str]:
    """`add_conditional_edges`가 받는 표입니다. `END`까지 넣습니다."""
    routes: dict[Hashable, str] = {END: END}
    routes.update({each.name: each.name for each in (*branches, refusal)})
    return routes


def _owner(call: ToolCall, branches: Sequence[Branch]) -> str | None:
    return next((each.name for each in branches if each.claims_call(call)), None)


def _calls(state: AgentState) -> list[ToolCall]:
    last = state[MESSAGES][-1]
    return list(last.tool_calls) if isinstance(last, AIMessage) else []
