from dataclasses import dataclass
from enum import StrEnum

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

    def __post_init__(self) -> None:
        if not self.chat_id:
            raise ValueError("chat_id가 비었습니다")
        if not self.message.strip():
            raise ValueError("빈 메시지로는 턴을 돌릴 수 없습니다")
        if not self.workspace_id:
            raise ValueError("workspace_id가 비었습니다")
        if self.scope is ChatScope.NOTE and not self.note_id:
            raise ValueError("scope가 note면 note_id가 있어야 합니다")
