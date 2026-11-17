"""채팅 턴 스트림의 사건입니다. 계약(`asyncapi-server-ai.yml`)의 사건과 하나씩 짝이 맞습니다."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.chat.approval import ApprovalDecision, ApprovalRequestVo

__all__ = [
    "ApprovalRequested",
    "ApprovalResolved",
    "NoteRef",
    "TextDelta",
    "ThinkingDelta",
    "ToolTarget",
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
    """도구가 실패했습니다. 턴은 계속됩니다."""


@dataclass(frozen=True, slots=True)
class TurnStarted:
    """턴을 시작했습니다. 턴마다 한 번 옵니다."""

    chat_id: str
    message_id: str


@dataclass(frozen=True, slots=True)
class TextDelta:
    delta: str


@dataclass(frozen=True, slots=True)
class ThinkingDelta:
    """모델이 답을 쓰기 전에 흘린 계획 문장입니다."""

    text: str


@dataclass(frozen=True, slots=True)
class ToolTarget:
    """도구가 향하는 대상입니다."""

    kind: Literal["note", "project", "query"]
    id: str | None = None
    title: str | None = None


@dataclass(frozen=True, slots=True)
class NoteRef:
    """이 턴에 근거로 본 회의록 하나입니다. 모델이 답에 인용했는지는 따지지 않습니다."""

    id: str
    title: str


@dataclass(frozen=True, slots=True)
class ToolStarted:
    tool_call_id: str
    tool: str
    summary: str | None = None
    target: ToolTarget | None = None
    """도구 카드가 가리키는 대상입니다."""

    args: Mapping[str, Any] | None = None
    """모델이 도구를 부른 인자입니다."""


@dataclass(frozen=True, slots=True)
class ToolFinished:
    tool_call_id: str
    """짝이 되는 `ToolStarted` 의 `tool_call_id` 와 같은 값입니다."""

    status: ToolStatus
    summary: str | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class ApprovalRequested:
    request: ApprovalRequestVo


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    approval_id: str
    decision: ApprovalDecision


@dataclass(frozen=True, slots=True)
class TurnFinished:
    """턴을 마쳤습니다. `content` 는 흘린 델타를 이어 붙인 전문입니다."""

    message_id: str
    content: str
    refs: tuple[NoteRef, ...] = ()
    """이 턴에 실제로 본 회의록입니다."""


@dataclass(frozen=True, slots=True)
class TurnFailed:
    """턴이 실패했습니다. 이 사건 뒤로 스트림이 끝나고 `TurnFinished` 는 오지 않습니다."""

    cause: DomainError
    message: str | None = None


type TurnEvent = (
    TurnStarted
    | TextDelta
    | ThinkingDelta
    | ToolStarted
    | ToolFinished
    | ApprovalRequested
    | ApprovalResolved
    | TurnFinished
    | TurnFailed
)
