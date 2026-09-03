"""부르기 직전에 provider가 자기 규칙으로 한 번 더 보는 자리.

공통 골격이 보는 것은 셋입니다. 이 intent에 그 도구가 있나, 연동이 됐나, 쓰기면
승인을 받았나. **provider마다 다른 규칙은 여기로 옵니다.**

프롬프트로만 유도하면 모델이 건너뜁니다. 되돌릴 수 없는 것을 프롬프트에 맡기지 않습니다.
"""

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AnyMessage, ToolMessage

__all__ = ["Guard", "allow_all", "has_succeeded"]

type Guard = Callable[[dict[str, Any], Sequence[AnyMessage]], str | None]
"""문자열을 내면 그 문구로 거절하고 실행하지 않습니다. `None`이면 통과입니다."""


def allow_all(call: dict[str, Any], messages: Sequence[AnyMessage]) -> str | None:
    """규칙을 등록하지 않은 provider입니다."""
    return None


def has_succeeded(messages: Sequence[AnyMessage], tool: str) -> bool:
    """이 핸드오프에서 그 도구가 성공한 적이 있나.

    `provider_messages`는 `prep`이 핸드오프마다 비우므로, 여기 남은 것은 이번
    작업 안에서 벌어진 일뿐입니다.
    """
    return any(
        isinstance(message, ToolMessage) and message.name == tool and message.status != "error"
        for message in messages
    )
