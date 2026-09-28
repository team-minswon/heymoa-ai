"""부르기 직전에 provider 가 자기 규칙으로 한 번 더 보는 자리입니다.

공통 골격은 이 intent 에 그 도구가 있나, 연동이 됐나, 쓰기면 승인을 받았나를 봅니다.
provider 마다 다른 규칙은 여기 둡니다. 프롬프트로만 유도하면 모델이 건너뜁니다.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, ToolMessage

__all__ = ["Guard", "allow_all", "guard_for"]

type Guard = Callable[[dict[str, Any], Sequence[AnyMessage]], str | None]
"""문자열을 내면 그 문구로 거절하고 실행하지 않습니다. `None` 이면 통과입니다."""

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
    """한 핸드오프에 이슈 생성은 한 번입니다.

    `external` 의 멱등 키는 재개가 같은 호출을 다시 실행하는 것만 막습니다. 모델이 스스로
    두 번 부르면 `tool_call_id` 가 달라서 키도 달라지고 이슈가 둘 생깁니다.
    """
    if call.get("name") != LINEAR_CREATE:
        return None
    return LINEAR_ALREADY_CREATED if _has_succeeded(messages, LINEAR_CREATE) else None


def _github(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    """생성 전에 검색을 거치고, 한 핸드오프에 생성은 한 번입니다.

    GitHub REST 에는 멱등 키가 없어서 중복을 막을 방법이 「만들기 전에 있는지 본다」 하나입니다.
    """
    if call.get("name") != GITHUB_CREATE:
        return None
    if _has_succeeded(messages, GITHUB_CREATE):
        return GITHUB_ALREADY_CREATED
    return None if _has_succeeded(messages, GITHUB_SEARCH) else GITHUB_SEARCH_FIRST


_GUARDS: Mapping[str, Guard] = {"linear": _linear, "github": _github}


def guard_for(name: str) -> Guard:
    """규칙을 등록하지 않은 provider 는 공통 골격만으로 돕니다."""
    return _GUARDS.get(name, allow_all)


def _has_succeeded(messages: Sequence[AnyMessage], tool: str) -> bool:
    """`provider_messages` 는 `prep` 이 핸드오프마다 비우므로 이번 작업 안의 호출만 봅니다."""
    return any(
        isinstance(message, ToolMessage) and message.name == tool and message.status != "error"
        for message in messages
    )
