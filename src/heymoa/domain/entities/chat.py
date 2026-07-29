from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

__all__ = ["ChatKind", "ChatScope", "ChatTurn"]


class ChatScope(StrEnum):
    WORKSPACE = "workspace"
    NOTE = "note"


class ChatKind(StrEnum):
    PERSONAL = "personal"
    SHARED = "shared"


@dataclass(frozen=True, slots=True)
class ChatTurn:
    chat_id: str
    message: str
    scope: ChatScope
    workspace_id: str
    chat_kind: ChatKind = ChatKind.PERSONAL
    note_id: str | None = None
    requested_by: str = ""
    credentials: Mapping[str, str] = field(default_factory=dict, repr=False, compare=False)
    """외부 도구의 단기 토큰입니다. `repr`에서 빠집니다. `%r`로 찍으면 통째로 로그에 남습니다."""

    def __post_init__(self) -> None:
        if self.scope is ChatScope.NOTE and not self.note_id:
            raise ValueError("scope가 note면 note_id가 있어야 합니다")
        object.__setattr__(self, "credentials", MappingProxyType(dict(self.credentials)))
