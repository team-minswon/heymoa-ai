"""당겨 온 노트. 회의가 진행 중일 수 있어 화자도 끝 시각도 없습니다."""

from dataclasses import dataclass, field
from enum import StrEnum

__all__ = ["MeetingStatus", "NoteBrief", "NoteSnapshot", "NoteSummary", "SpokenLine"]


class MeetingStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    PAUSED = "PAUSED"
    ENDED = "ENDED"


@dataclass(frozen=True, slots=True)
class SpokenLine:
    text: str
    start_ms: int = 0


@dataclass(frozen=True, slots=True)
class NoteSummary:
    overview: str = ""
    action_items: str = ""
    insights: str = ""


@dataclass(frozen=True, slots=True)
class NoteSnapshot:
    """이 턴 시점의 노트 하나입니다. 다음 턴에는 다시 당깁니다."""

    note_id: str
    title: str
    status: MeetingStatus
    lines: tuple[SpokenLine, ...] = ()
    summary: NoteSummary | None = None
    """진행 중인 회의는 None입니다. 빈 요약과 다릅니다."""


@dataclass(frozen=True, slots=True)
class NoteBrief:
    """목록의 한 줄입니다. 본문이 필요하면 따로 읽습니다."""

    note_id: str
    title: str
    status: MeetingStatus
    created_at: str = ""
    has_summary: bool = False


@dataclass(frozen=True, slots=True)
class WorkspaceNotes:
    """한 워크스페이스의 노트 전부입니다. 여기 없는 노트는 읽을 수 없습니다."""

    workspace_id: str
    notes: tuple[NoteBrief, ...] = field(default_factory=tuple)

    def allows(self, note_id: str) -> bool:
        return any(note.note_id == note_id for note in self.notes)

    @property
    def note_ids(self) -> tuple[str, ...]:
        return tuple(note.note_id for note in self.notes)
