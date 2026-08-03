"""계약(`asyncapi-server-ai.yml`)의 사건과 하나씩 짝이 맞습니다. 우리 어휘로 한 겹 두는
이유는 계약이 바뀌어도 agent가 안 바뀌게 하려는 것입니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest

__all__ = [
    "ApprovalRequested",
    "ApprovalResolved",
    "TextDelta",
    "ToolFinished",
    "ToolStarted",
    "ToolStatus",
    "TurnEvent",
    "TurnFailed",
    "TurnFinished",
    "TurnStarted",
]


class ToolStatus(StrEnum):
    SUCCESS = "success"
    ERROR = "error"
    """실패해도 턴은 계속됩니다. 도구 하나가 안 된 것뿐입니다."""


@dataclass(frozen=True, slots=True)
class TurnStarted:
    """턴당 한 번입니다."""

    chat_id: str
    message_id: str


@dataclass(frozen=True, slots=True)
class TextDelta:
    delta: str


@dataclass(frozen=True, slots=True)
class ToolStarted:
    tool_call_id: str
    tool: str
    summary: str | None = None
    args: Mapping[str, Any] | None = None
    """모델이 이 도구에 넘긴 인자입니다. 사용자에게 나가지 않고 평가만 읽습니다."""


@dataclass(frozen=True, slots=True)
class ToolFinished:
    tool_call_id: str
    """`ToolStarted`와 같은 값이어야 짝이 지어집니다."""

    status: ToolStatus
    summary: str | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class ApprovalRequested:
    request: ApprovalRequest


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    approval_id: str
    decision: ApprovalDecision


@dataclass(frozen=True, slots=True)
class TurnFinished:
    """`content`는 흘린 델타를 이어 붙인 전문입니다."""

    message_id: str
    content: str


@dataclass(frozen=True, slots=True)
class TurnFailed:
    """이 뒤로 스트림이 끝납니다. `TurnFinished`는 오지 않습니다."""

    cause: DomainError


type TurnEvent = (
    TurnStarted
    | TextDelta
    | ToolStarted
    | ToolFinished
    | ApprovalRequested
    | ApprovalResolved
    | TurnFinished
    | TurnFailed
)
