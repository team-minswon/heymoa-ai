"""heymoa-server와 주고받는 wire 포맷입니다. 원본은 계약(`openapi3-*.yml`)입니다."""

from typing import Literal

from pydantic import BaseModel, Field

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBrief,
    NoteSnapshot,
    NoteSummary,
    SpokenLine,
)
from heymoa.domain.entities.analysis import AnalysisResult

__all__ = [
    "AnalysisErrorBody",
    "FailedCallback",
    "NoteContextBody",
    "SucceededCallback",
    "WorkspaceNotesBody",
]


def _status(value: str) -> MeetingStatus:
    # 계약 밖의 값은 끝난 회의로 봅니다.
    return MeetingStatus(value) if value in MeetingStatus else MeetingStatus.ENDED


class TranscriptLineBody(BaseModel):
    text: str
    startMs: int = 0  # noqa: N815 — 계약이 camelCase입니다


class NoteSummaryBody(BaseModel):
    overview: str = ""
    actionItems: str = ""  # noqa: N815
    insights: str = ""


class NoteContextBody(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815
    transcript: list[TranscriptLineBody] = Field(default_factory=list)
    analysis: NoteSummaryBody | None = None

    def to_snapshot(self) -> NoteSnapshot:
        return NoteSnapshot(
            note_id=self.noteId,
            title=self.title,
            status=_status(self.meetingStatus),
            lines=tuple(SpokenLine(line.text, line.startMs) for line in self.transcript),
            summary=NoteSummary(
                overview=self.analysis.overview,
                action_items=self.analysis.actionItems,
                insights=self.analysis.insights,
            )
            if self.analysis
            else None,
        )


class WorkspaceNoteBody(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815
    createdAt: str = ""  # noqa: N815
    hasAnalysis: bool = False  # noqa: N815

    def to_brief(self) -> NoteBrief:
        return NoteBrief(
            note_id=self.noteId,
            title=self.title,
            status=_status(self.meetingStatus),
            created_at=self.createdAt,
            has_summary=self.hasAnalysis,
        )


class WorkspaceNotesBody(BaseModel):
    notes: list[WorkspaceNoteBody] = Field(default_factory=list)


class SucceededCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    overview: str
    actionItems: str  # noqa: N815
    insights: str

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        return cls(
            analysisId=analysis_id,
            overview=result.sections.get("overview", ""),
            actionItems=result.sections.get("action_items", ""),
            insights=result.sections.get("insights", ""),
        )


class AnalysisErrorBody(BaseModel):
    code: str
    message: str


class FailedCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisErrorBody
