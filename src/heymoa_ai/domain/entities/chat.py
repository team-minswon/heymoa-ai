"""채팅 한 턴의 입력과, 그 턴이 내는 사건들.

**wire 스키마가 아닙니다.** `presentation/schemas/chat_events.py`가 계약 형식이고
여기는 그 안쪽입니다. 둘을 나누는 이유는 레이어 계약뿐입니다 — infrastructure가
presentation을 import하면 `lint-imports`가 막습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

__all__ = [
    "ChatKind",
    "ChatScope",
    "ChatTurn",
    "ChatTurnEvent",
    "TextDelta",
    "TurnFailed",
    "TurnFinished",
    "TurnStarted",
]

ChatScope = Literal["workspace", "note"]
ChatKind = Literal["personal", "shared"]


@dataclass(frozen=True, slots=True)
class ChatTurn:
    """server가 보낸 한 턴입니다. 전사는 여기 없습니다 — 우리가 매 턴 당겨옵니다."""

    chat_id: str
    message: str
    scope: ChatScope
    workspace_id: str
    chat_kind: ChatKind = "personal"
    note_id: str | None = None
    requested_by: str = ""
    credentials: Mapping[str, str] = field(default_factory=dict)
    """외부 도구의 단기 토큰입니다. **요청 스코프에만 삽니다** — state에도 로그에도 안 갑니다."""


@dataclass(frozen=True, slots=True)
class TurnStarted:
    """assistant 응답의 시작. 턴당 정확히 1회입니다."""

    chat_id: str
    message_id: str


@dataclass(frozen=True, slots=True)
class TextDelta:
    delta: str


@dataclass(frozen=True, slots=True)
class TurnFinished:
    """정상 종료. `content`는 흘린 델타를 이어붙인 전문입니다."""

    message_id: str
    content: str


@dataclass(frozen=True, slots=True)
class TurnFailed:
    """복구 불가 오류. 이 뒤로 스트림이 끝나고 `TurnFinished`는 오지 않습니다."""

    code: str
    message: str


ChatTurnEvent = TurnStarted | TextDelta | TurnFinished | TurnFailed
