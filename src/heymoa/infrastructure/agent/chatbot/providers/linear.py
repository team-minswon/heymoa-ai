"""Linear 하위 agent의 규칙.

공통 골격과 다른 것은 하나입니다. **한 핸드오프에 이슈 생성은 한 번입니다.**

`external`의 멱등 키는 재개가 **같은** 호출을 다시 실행하는 것만 막습니다. 모델이
스스로 두 번 부르면 `tool_call_id`가 달라서 키도 달라지고 이슈가 둘 생깁니다.
"""

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AnyMessage

from heymoa.infrastructure.agent.chatbot.providers.guard import has_succeeded

__all__ = ["NAME", "guard_call"]

NAME = "linear"

CREATE = "linear_create_issue"

ALREADY_CREATED = (
    "이 작업에서 이슈를 이미 만들었습니다. 다시 만들지 말고,"
    " 만든 이슈를 고쳐야 하면 linear_update_issue를 쓰거나 결과를 요약해 주세요."
)


def guard_call(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    if call.get("name") != CREATE:
        return None
    return ALREADY_CREATED if has_succeeded(messages, CREATE) else None
