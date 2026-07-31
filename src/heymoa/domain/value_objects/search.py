from dataclasses import dataclass
from typing import Self

__all__ = ["NoteScope", "SearchHit"]


@dataclass(frozen=True, slots=True)
class NoteScope:
    """한 워크스페이스에 속한다고 확인된 노트 목록입니다."""

    workspace_id: str
    note_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.workspace_id:
            raise ValueError("workspace_id가 비었습니다")
        object.__setattr__(self, "note_ids", tuple(self.note_ids))

    @classmethod
    def empty(cls, workspace_id: str) -> Self:
        return cls(workspace_id, ())

    def __bool__(self) -> bool:
        return bool(self.note_ids)


@dataclass(frozen=True, slots=True)
class SearchHit:
    """어느 노트 어느 지점에서 이 말이 나왔는지입니다."""

    note_id: str
    text: str
    start_ms: int

    def __post_init__(self) -> None:
        if not self.note_id:
            raise ValueError("note_id가 비었습니다")
        if self.start_ms < 0:
            raise ValueError("시각이 음수입니다")
