"""당겨 온 노트. 리트리버·렌더·조회 테스트가 같이 씁니다."""

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBrief,
    NoteSnapshot,
    NoteSummary,
    SpokenLine,
    WorkspaceNotes,
)

__all__ = ["DEFAULT_SUMMARY", "SPOKEN", "TITLE", "brief", "snapshot", "workspace"]

TITLE = "7월 3주차 스프린트 회의"
SPOKEN = "배포 스크립트를 고칩시다"
DEFAULT_SUMMARY = NoteSummary(overview="배포 논의", action_items="- 고치기", insights="- 수동이다")


def snapshot(
    note_id: str = "0NOTE00000001",
    *,
    status: MeetingStatus = MeetingStatus.ENDED,
    summarized: bool = True,
    summary: NoteSummary | None = None,
) -> NoteSnapshot:
    """끝난 회의의 노트입니다. 진행 중이면 요약이 `None`입니다 — 빈 요약과 다릅니다."""
    return NoteSnapshot(
        note_id=note_id,
        title=TITLE,
        status=status,
        lines=(SpokenLine(SPOKEN, 0),),
        summary=(summary or DEFAULT_SUMMARY) if summarized else None,
    )


def brief(note_id: str = "0NOTE00000001", *, has_summary: bool = True) -> NoteBrief:
    return NoteBrief(
        note_id=note_id,
        title=TITLE,
        status=MeetingStatus.ENDED,
        created_at="2026-07-22T00:00:00Z",
        has_summary=has_summary,
    )


def workspace(*notes: NoteBrief, workspace_id: str = "01JWORKSPACE1") -> WorkspaceNotes:
    """안 주면 노트 하나짜리입니다."""
    return WorkspaceNotes(workspace_id=workspace_id, notes=notes or (brief(),))
