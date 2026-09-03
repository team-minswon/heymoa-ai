"""provider가 위로 올려보내는 한 줄. 오케스트레이터가 보는 것은 이것뿐입니다."""

from typing import Any

from heymoa.infrastructure.agent.chatbot.providers import exits
from heymoa.infrastructure.agent.chatbot.state import PROVIDER_MESSAGES, SUMMARY, ProviderState
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text
from heymoa.infrastructure.agent.nodes import Node

__all__ = ["build_stop_node", "summarize_finish"]


def _summarize_finish(state: ProviderState) -> dict[str, Any]:
    """도구를 더 안 부르고 끝났습니다. 마지막 말이 곧 결과입니다."""
    return {SUMMARY: to_visible_text(getattr(state[PROVIDER_MESSAGES][-1], "content", ""))}


def build_stop_node(max_failures: int) -> Node:
    """중간에 끊겼습니다. **사유와 함께 이미 실행된 것을 반드시 같이 올립니다.**"""

    def stop(state: ProviderState) -> dict[str, Any]:
        messages = state[PROVIDER_MESSAGES]
        reason = exits.stop_reason(messages, max_failures)
        done = exits.executed_note(messages)
        return {SUMMARY: f"{reason}\n\n{done}" if done else reason}

    return stop


summarize_finish: Node = _summarize_finish
"""도구를 더 안 부르고 끝났습니다."""
