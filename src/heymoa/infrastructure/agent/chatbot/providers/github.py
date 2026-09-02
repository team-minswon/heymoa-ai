"""GitHub 하위 agent의 규칙.

**생성 전에 검색을 반드시 거칩니다.** GitHub REST에는 멱등 키가 없어서 Linear처럼
API로 중복을 막을 수 없습니다. 남은 방법이 "만들기 전에 있는지 본다" 하나인데,
그것을 프롬프트에만 적으면 모델이 건너뜁니다.

한 핸드오프에 생성도 한 번입니다. Linear와 같은 이유입니다.
"""

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AnyMessage

from heymoa.infrastructure.agent.chatbot.providers.guard import has_succeeded

__all__ = ["NAME", "guard_call"]

NAME = "github"

CREATE = "github_create_issue"
SEARCH = "github_search_issues"

SEARCH_FIRST = (
    "만들기 전에 github_search_issues로 같은 이슈가 이미 있는지 확인해 주세요."
    " 확인한 뒤에 다시 부르면 실행됩니다."
)

ALREADY_CREATED = "이 작업에서 이슈를 이미 만들었습니다. 다시 만들지 말고 결과를 요약해 주세요."


def guard_call(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    if call.get("name") != CREATE:
        return None
    if has_succeeded(messages, CREATE):
        return ALREADY_CREATED
    return None if has_succeeded(messages, SEARCH) else SEARCH_FIRST
