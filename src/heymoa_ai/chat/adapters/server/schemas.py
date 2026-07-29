"""heymoa-server의 내부 조회 API가 돌려주는 wire 포맷입니다."""

from pydantic import BaseModel, Field

__all__ = ["NoteContext", "NoteSummary", "TranscriptLine", "WorkspaceNote", "WorkspaceNotes"]


class TranscriptLine(BaseModel):
    """조회 응답의 전사 한 줄입니다.

    **`endMs`도 `speaker`도 없습니다.** 분석 payload(`TranscriptSegment`)와 다릅니다 —
    그쪽은 회의가 끝난 뒤의 확정 전사고 이쪽은 진행 중일 수 있는 조회 응답입니다.
    """

    text: str
    startMs: int = 0  # noqa: N815 — 계약이 camelCase입니다


class NoteSummary(BaseModel):
    """분석 결과 셋입니다. 회의가 진행 중이면 통째로 `null`로 옵니다."""

    overview: str = ""
    actionItems: str = ""  # noqa: N815
    insights: str = ""


class NoteContext(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815 — IN_PROGRESS | PAUSED | ENDED
    transcript: list[TranscriptLine] = Field(default_factory=list)
    analysis: NoteSummary | None = None


class WorkspaceNote(BaseModel):
    noteId: str  # noqa: N815
    title: str = ""
    meetingStatus: str = ""  # noqa: N815
    createdAt: str = ""  # noqa: N815
    hasAnalysis: bool = False  # noqa: N815


class WorkspaceNotes(BaseModel):
    notes: list[WorkspaceNote] = Field(default_factory=list)
