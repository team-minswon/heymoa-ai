"""다음 갈래를 고릅니다."""

from collections.abc import Hashable, Sequence

from langchain_core.messages import AIMessage
from langgraph.graph import END
from langgraph.types import Send

from heymoa.infrastructure.agent.chatbot.graph_state import MESSAGES, AgentState
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall

__all__ = ["route", "route_map"]


def route(state: AgentState, branches: Sequence[Branch], refusal: Branch) -> str | list[Send]:
    """다음 갈래를 고릅니다.

    호출이 없으면 끝입니다. 한 갈래가 호출을 모두 맡으면 그리로 보내고, 호출이 모두 호출마다
    보내는 갈래(`fan_out`)의 것이면 호출마다 따로 보냅니다. 섞였으면 남는 것을 답하는 갈래
    (`answers_leftovers`)가, 그것도 없으면 거절 갈래가 통째로 받습니다.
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
    """`add_conditional_edges` 가 받는 표를 `END` 까지 넣어 돌려줍니다."""
    routes: dict[Hashable, str] = {END: END}
    routes.update({each.name: each.name for each in (*branches, refusal)})
    return routes


def _fan_out(calls: Sequence[ToolCall], branches: Sequence[Branch]) -> list[Send]:
    """호출마다 맡은 갈래가 따로 보내는 갈래면 그 `Send` 들을, 하나라도 아니면 빈 목록을 돌려줍니다."""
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
