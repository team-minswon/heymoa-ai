"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 다른 쪽이 그쪽을 물게 되고,
같은 노트가 도구로 읽힐 때와 컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes

__all__ = ["EMPTY_INDEX", "NO_SUMMARY", "NO_TRANSCRIPT", "note", "index"]

NO_TRANSCRIPT = "(전사가 아직 없습니다)"
NO_SUMMARY = "이 회의는 아직 진행 중이라 요약이 없습니다."
EMPTY_INDEX = "# 워크스페이스 노트 목록\n\n(아직 노트가 없습니다)"


def note(snapshot: NoteSnapshot) -> str:
    """제목, 요약, 전사 순서입니다. 자라는 것이 맨 뒤여야 프롬프트 캐시가 삽니다."""
    return f"# {snapshot.title}\n\n{_summary(snapshot)}\n\n## 전사\n{_transcript(snapshot)}"


def index(notes: WorkspaceNotes) -> str:
    """목록 한 줄씩입니다. 본문은 도구가 필요할 때 읽습니다."""
    if not notes.notes:
        return EMPTY_INDEX
    lines = "\n".join(
        f"- `{each.note_id}` {each.title} ({each.created_at[:10]}, {each.status}, "
        f"요약 {'있음' if each.has_summary else '없음'})"
        for each in notes.notes
    )
    return f"# 워크스페이스 노트 목록\n\n{lines}"


def _summary(snapshot: NoteSnapshot) -> str:
    if snapshot.summary is None:
        return NO_SUMMARY
    return (
        f"## 요약\n{snapshot.summary.overview}\n\n"
        f"## 액션아이템\n{snapshot.summary.action_items}\n\n"
        f"## 인사이트\n{snapshot.summary.insights}"
    )


def _transcript(snapshot: NoteSnapshot) -> str:
    return "\n".join(line.text for line in snapshot.lines) or NO_TRANSCRIPT
