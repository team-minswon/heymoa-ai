"""노트 조회 계약의 wire 모델. 원본은 `openapi3-ai.yml`의 `getInternalNoteContext`다."""

from pydantic import Field

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBrief,
    NoteSnapshot,
    NoteSummary,
    SpokenLine,
)
from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = ["NoteContextBody", "WorkspaceNoteBody", "WorkspaceNotesBody"]


def _status(value: str) -> MeetingStatus:
    # 계약 밖의 값은 끝난 회의로 본다.
    return MeetingStatus(value) if value in MeetingStatus else MeetingStatus.ENDED


class TranscriptLineBody(ServerBody):
    text: str
    start_ms: int = 0
    speaker: str | None = None


class NoteSummaryBody(ServerBody):
    overview: str = ""
    action_items: str = ""
    decisions: str = ""


class NoteContextBody(ServerBody):
    note_id: str
    title: str = ""
    meeting_status: str = ""
    transcript: list[TranscriptLineBody] = Field(default_factory=list)
    analysis: NoteSummaryBody | None = None

    def to_snapshot(self) -> NoteSnapshot:
        return NoteSnapshot(
            note_id=self.note_id,
            title=self.title,
            status=_status(self.meeting_status),
            lines=tuple(
                SpokenLine(line.text, line.start_ms, line.speaker or "") for line in self.transcript
            ),
            summary=NoteSummary(
                overview=self.analysis.overview,
                action_items=self.analysis.action_items,
                decisions=self.analysis.decisions,
            )
            if self.analysis
            else None,
        )


class WorkspaceNoteBody(ServerBody):
    note_id: str
    title: str = ""
    project_id: str = ""
    project_title: str = ""
    meeting_status: str = ""
    created_at: str = ""
    has_analysis: bool = False

    def to_brief(self) -> NoteBrief:
        return NoteBrief(
            note_id=self.note_id,
            title=self.title,
            status=_status(self.meeting_status),
            project_id=self.project_id,
            project_title=self.project_title,
            created_at=self.created_at,
            has_summary=self.has_analysis,
        )


class WorkspaceNotesBody(ServerBody):
    notes: list[WorkspaceNoteBody] = Field(default_factory=list)
