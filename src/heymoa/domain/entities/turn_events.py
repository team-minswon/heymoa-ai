from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.entities.approval import ApprovalDecision
from heymoa.domain.exceptions import ErrorCode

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


@dataclass(frozen=True, slots=True)
class TurnStarted:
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


@dataclass(frozen=True, slots=True)
class ToolFinished:
    tool_call_id: str
    status: ToolStatus
    summary: str | None = None
    url: str | None = None
    """`ERROR`여도 스트림은 계속됩니다. 도구 401이 여기로 옵니다."""


@dataclass(frozen=True, slots=True)
class ApprovalRequested:
    approval_id: str
    tool_call_id: str
    tool: str
    summary: str | None = None


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    approval_id: str
    decision: ApprovalDecision


@dataclass(frozen=True, slots=True)
class TurnFinished:
    message_id: str
    content: str


@dataclass(frozen=True, slots=True)
class TurnFailed:
    code: ErrorCode
    message: str
    """이 뒤로 스트림이 끝납니다. `TurnFinished`는 오지 않습니다."""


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
