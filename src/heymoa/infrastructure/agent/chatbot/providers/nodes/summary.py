"""provider 가 오케스트레이터로 올려보내는 한 줄을 만듭니다."""

from typing import Any

from heymoa.infrastructure.agent.chatbot.graph_state import (
    PROVIDER_MESSAGES,
    SUMMARY,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.providers import exits
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.agent.nodes import Node

__all__ = ["build_stop_node", "summarize_finish"]


def _summarize_finish(state: ProviderState) -> dict[str, Any]:
    """도구를 더 안 부르고 끝난 결과를 요약합니다. 마지막 말이 곧 결과입니다."""
    return {SUMMARY: to_visible_text(getattr(state[PROVIDER_MESSAGES][-1], "content", ""))}


def build_stop_node(max_failures: int) -> Node:
    """중간에 끊긴 루프의 사유와 이미 실행된 것을 함께 올리는 노드를 만듭니다."""

    def stop(state: ProviderState) -> dict[str, Any]:
        messages = state[PROVIDER_MESSAGES]
        reason = exits.stop_reason(messages, max_failures)
        done = exits.executed_note(messages)
        return {SUMMARY: f"{reason}\n\n{done}" if done else reason}

    return stop


summarize_finish: Node = _summarize_finish
"""도구를 더 안 부르고 끝난 결과를 요약합니다."""
