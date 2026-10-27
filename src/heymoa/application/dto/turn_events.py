"""계약(`asyncapi-server-ai.yml`)의 사건과 하나씩 짝이 맞는 우리 어휘입니다."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequestVo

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
class ThinkingDelta:
    """모델이 답을 쓰기 전에 흘린 계획 문장입니다. web 이 답변 본문과 갈라 접이식으로 그립니다.

    문구를 만들지 않습니다. 구조만 내리고 표현은 web이 정합니다.
    """

    text: str


@dataclass(frozen=True, slots=True)
class ToolTarget:
    """이 도구가 무엇을 향하는지. web이 누를 수 있는 칩으로 그립니다.

    `summary` 문자열로는 못 하는 것이 이것입니다 — 눌러서 그 회의록으로 가려면 구조가 있어야
    합니다. 모르는 `kind`가 오면 web은 `summary`로 폴백하므로 도구가 늘어도 화면이 안 깨집니다.
    """

    kind: Literal["note", "project", "query"]
    id: str | None = None
    title: str | None = None


@dataclass(frozen=True, slots=True)
class NoteRef:
    """이 턴에 근거로 쓴 회의록 하나입니다.

    「본 것」이지 「인용한 것」이 아닙니다. 모델이 그 근거를 답의 어느 주장에 썼는지는
    안 봅니다 — 그건 판정이 필요하고, 지금 계약이 답하는 것은 "무엇을 봤나"입니다.

    번호 각주(`marker`·`quote`)를 위한 자리를 미리 두지 않습니다. 그 단계는 검색 유사도
    문턱과 정확도 측정이 둘 다 통과해야 열리고 둘 다 아직 없습니다. 열릴 때 optional
    필드를 더하는 것은 덧붙이는 변경이라 미리 파 두어 얻는 것이 없습니다.
    """

    id: str
    title: str


@dataclass(frozen=True, slots=True)
class ToolStarted:
    tool_call_id: str
    tool: str
    summary: str | None = None
    target: ToolTarget | None = None
    """카드가 가리키는 곳입니다. 이건 계약에 싣습니다 — web이 눌러서 그 회의록으로 갑니다."""

    args: Mapping[str, Any] | None = None
    """모델이 이 도구를 무엇으로 불렀는지입니다. 계약에 싣습니다.

    승인 카드가 어느 프로젝트에 어떤 설명으로 만드는지를 보여 주는 재료입니다. 요약 한 줄로는
    사람이 무엇을 승인하는지 알 수 없습니다.
    """


@dataclass(frozen=True, slots=True)
class ToolFinished:
    tool_call_id: str
    """`ToolStarted`와 같은 값이어야 짝이 지어집니다."""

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
    """`content`는 흘린 델타를 이어 붙인 전문입니다."""

    message_id: str
    content: str
    refs: tuple[NoteRef, ...] = ()
    """이 턴에 실제로 본 회의록입니다. 모델이 인용했는지는 안 봅니다."""


@dataclass(frozen=True, slots=True)
class TurnFailed:
    """이 뒤로 스트림이 끝납니다. `TurnFinished`는 오지 않습니다."""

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
