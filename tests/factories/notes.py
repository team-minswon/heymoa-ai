"""당겨 온 노트. 리트리버·렌더·조회 테스트가 같이 씁니다."""

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBrief,
    NoteSnapshot,
    NoteSummary,
    SpokenLine,
    WorkspaceNotes,
)

__all__ = [
    "DEFAULT_SUMMARY",
    "PROJECT_ID",
    "PROJECT_TITLE",
    "SPOKEN",
    "TITLE",
    "brief",
    "snapshot",
    "workspace",
]

TITLE = "7월 3주차 스프린트 회의"
SPOKEN = "배포 스크립트를 고칩시다"
DEFAULT_SUMMARY = NoteSummary(
    overview="배포 논의", action_items="- 고치기", decisions="- 주 1회 유지"
)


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


PROJECT_ID = "01JPROJECT001"
PROJECT_TITLE = "결제 개편"


def brief(
    note_id: str = "0NOTE00000001",
    *,
    has_summary: bool = True,
    project_id: str = PROJECT_ID,
    project_title: str = PROJECT_TITLE,
) -> NoteBrief:
    return NoteBrief(
        note_id=note_id,
        title=TITLE,
        status=MeetingStatus.ENDED,
        project_id=project_id,
        project_title=project_title,
        created_at="2026-07-22T00:00:00Z",
        has_summary=has_summary,
    )


def workspace(*notes: NoteBrief, workspace_id: str = "01JWORKSPACE1") -> WorkspaceNotes:
    """안 주면 노트 하나짜리입니다."""
    return WorkspaceNotes(workspace_id=workspace_id, notes=notes or (brief(),))
