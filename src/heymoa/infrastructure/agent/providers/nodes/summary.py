"""provider가 위로 올려보내는 한 줄. 오케스트레이터가 보는 것은 이것뿐입니다."""

from typing import Any

from heymoa.infrastructure.agent.providers import exits
from heymoa.infrastructure.agent.state import PROVIDER_MESSAGES, SUMMARY, Node, ProviderState

__all__ = ["build_stop", "finish"]


def _finish(state: ProviderState) -> dict[str, Any]:
    """도구를 더 안 부르고 끝났습니다. 마지막 말이 곧 결과입니다."""
    return {SUMMARY: _text(state[PROVIDER_MESSAGES][-1])}


def build_stop(max_failures: int) -> Node:
    """중간에 끊겼습니다. **사유와 함께 이미 실행된 것을 반드시 같이 올립니다.**"""

    def stop(state: ProviderState) -> dict[str, Any]:
        messages = state[PROVIDER_MESSAGES]
        reason = exits.reason(messages, max_failures)
        done = exits.executed(messages)
        return {SUMMARY: f"{reason}\n\n{done}" if done else reason}

    return stop


def _text(message: object) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    return "".join(part for part in content if isinstance(part, str))


finish: Node = _finish
"""도구를 더 안 부르고 끝났습니다."""
