"""다음 갈래를 고릅니다. 판정은 각 갈래의 `claims` 가 갖고, 여기는 누가 맡나만 묻습니다."""

from collections.abc import Hashable, Sequence

from langchain_core.messages import AIMessage
from langgraph.graph import END
from langgraph.types import Send

from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, AgentState

__all__ = ["route", "route_map"]


def route(state: AgentState, branches: Sequence[Branch], refusal: Branch) -> str | list[Send]:
    """호출이 없으면 그게 답입니다. 하나의 갈래가 전부를 맡을 때만 그리로 보냅니다.

    호출이 전부 호출마다 보내는 갈래(`fan_out`)의 것이면 호출마다 따로 보냅니다. 그 갈래들은 서로를
    기다리지 않고 함께 돌고, 끝나면 오케스트레이터가 한 번 다시 돕니다.

    섞인 호출을 쪼개서 보내지 않습니다. 한 갈래가 답하지 않은 `tool_call`이 남으면
    다음 모델 호출이 400으로 죽어서, 섞였으면 한 갈래가 통째로 답합니다. 섞인 것 중에
    남는 것을 답하는 갈래(`answers_leftovers`)의 호출이 있으면 그 갈래가, 없으면 거절
    갈래가 받습니다.
    """
    calls = _calls(state)
    if not calls:
        return END
    if sends := _fan_out(calls, branches):
        return sends
    owners = {_owner(call, branches) for call in calls}
    if len(owners) == 1 and (owner := next(iter(owners))) is not None:
        return owner
    leftovers = (each.name for each in branches if each.answers_leftovers and each.name in owners)
    return next(leftovers, refusal.name)


def route_map(branches: Sequence[Branch], refusal: Branch) -> dict[Hashable, str]:
    """`add_conditional_edges`가 받는 표입니다. `END`까지 넣습니다."""
    routes: dict[Hashable, str] = {END: END}
    routes.update({each.name: each.name for each in (*branches, refusal)})
    return routes


def _fan_out(calls: Sequence[ToolCall], branches: Sequence[Branch]) -> list[Send]:
    """호출마다 맡은 갈래가 따로 보내는 갈래면 그 `Send` 들이고, 하나라도 아니면 비어 있습니다."""
    owners = [next((each for each in branches if each.claims_call(call)), None) for call in calls]
    if not all(owner is not None and owner.fan_out is not None for owner in owners):
        return []
    return [
        Send(owner.name, owner.fan_out(call))
        for owner, call in zip(owners, calls, strict=True)
        if owner is not None and owner.fan_out is not None
    ]


def _owner(call: ToolCall, branches: Sequence[Branch]) -> str | None:
    return next((each.name for each in branches if each.claims_call(call)), None)


def _calls(state: AgentState) -> list[ToolCall]:
    last = state[MESSAGES][-1]
    return list(last.tool_calls) if isinstance(last, AIMessage) else []
