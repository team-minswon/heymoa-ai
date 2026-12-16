"""부르기 직전에 provider 마다의 규칙으로 호출을 한 번 더 봅니다."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, ToolMessage

__all__ = ["Guard", "allow_all", "guard_for"]

type Guard = Callable[[dict[str, Any], Sequence[AnyMessage]], str | None]
"""문자열을 내면 그 문구로 거절하고 실행하지 않습니다. None 이면 통과입니다."""

LINEAR_CREATE = "linear_create_issue"
LINEAR_ALREADY_CREATED = (
    "이 작업에서 이슈를 이미 만들었습니다. 다시 만들지 말고,"
    " 만든 이슈를 고쳐야 하면 linear_update_issue를 쓰거나 결과를 요약해 주세요."
)

GITHUB_CREATE = "github_create_issue"
GITHUB_SEARCH = "github_search_issues"
GITHUB_SEARCH_FIRST = (
    "만들기 전에 github_search_issues로 같은 이슈가 이미 있는지 확인해 주세요."
    " 확인한 뒤에 다시 부르면 실행됩니다."
)
GITHUB_ALREADY_CREATED = (
    "이 작업에서 이슈를 이미 만들었습니다. 다시 만들지 말고 결과를 요약해 주세요."
)


def allow_all(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    return None


def _linear(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    """한 핸드오프에서 이슈 생성은 한 번만 허용합니다."""
    if call.get("name") != LINEAR_CREATE:
        return None
    return LINEAR_ALREADY_CREATED if _has_succeeded(messages, LINEAR_CREATE) else None


def _github(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    """생성 전에 검색을 거치게 하고, 한 핸드오프에서 생성은 한 번만 허용합니다."""
    if call.get("name") != GITHUB_CREATE:
        return None
    if _has_succeeded(messages, GITHUB_CREATE):
        return GITHUB_ALREADY_CREATED
    return None if _has_succeeded(messages, GITHUB_SEARCH) else GITHUB_SEARCH_FIRST


_GUARDS: Mapping[str, Guard] = {"linear": _linear, "github": _github}


def guard_for(name: str) -> Guard:
    """provider 의 규칙을 돌려줍니다. 등록하지 않은 provider 는 공통 골격만으로 돕니다."""
    return _GUARDS.get(name, allow_all)


def _has_succeeded(messages: Sequence[AnyMessage], tool: str) -> bool:
    """이번 작업 안에서 그 도구가 성공했는지 봅니다."""
    return any(
        isinstance(message, ToolMessage) and message.name == tool and message.status != "error"
        for message in messages
    )
