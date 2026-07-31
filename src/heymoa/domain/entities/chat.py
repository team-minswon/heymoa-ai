from dataclasses import dataclass, fields
from enum import StrEnum

__all__ = ["ChatKind", "ChatScope", "ChatTurn", "ProfileMatch"]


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
        if self.scope == ChatScope.NOTE and not self.note_id:
            raise ValueError("scope가 note면 note_id가 있어야 합니다")


@dataclass(frozen=True, slots=True)
class ProfileMatch:
    """어떤 대화에 이 역할이 걸리나. 비운 축은 안 따집니다."""

    scope: ChatScope | None = None
    kind: ChatKind | None = None

    def matches(self, turn: ChatTurn) -> bool:
        """**`is`로 비교하지 않습니다.**

        `ChatScope`도 `ChatKind`도 `StrEnum`이라 같은 값이 문자열로 들어올 수 있습니다.
        `is`로 보면 그때 아무 역할도 안 걸려서, 노트 대화가 조용히 워크스페이스 역할로
        떨어집니다. 모델은 노트 본문 대신 빈 목록을 받고 "노트가 없습니다"라고 답합니다.
        """
        return (self.scope is None or self.scope == turn.scope) and (
            self.kind is None or self.kind == turn.chat_kind
        )

    @property
    def specificity(self) -> int:
        """적어 둔 조건의 개수입니다. 겹치면 많은 쪽이 이깁니다."""
        return sum(getattr(self, field.name) is not None for field in fields(self))
