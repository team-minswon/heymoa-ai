"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 다른 쪽이 그쪽을 물게 되고,
같은 노트가 도구로 읽힐 때와 컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes

__all__ = [
    "EMPTY_INDEX",
    "MAX_SUMMARY_CHARS",
    "NO_SUMMARY",
    "NO_TRANSCRIPT",
    "SUMMARY_CLIPPED",
    "note",
    "index",
]

NO_TRANSCRIPT = "(전사가 아직 없습니다)"
NO_SUMMARY = "이 회의는 아직 진행 중이라 요약이 없습니다."
EMPTY_INDEX = "# 워크스페이스 노트 목록\n\n(아직 노트가 없습니다)"

MAX_SUMMARY_CHARS = 4000
"""요약 세 절을 합친 덩어리의 상한입니다. 요약이 노트의 절반을 넘지 못하게 잡았습니다."""

MIN_CLIPPED_TAIL = 100
"""행 중간에서 잘라 남길 조각의 최소 길이입니다. 이보다 짧으면 그 행을 통째로 뺍니다."""

SUMMARY_CLIPPED = "\n\n(요약은 여기까지가 전부입니다)"
"""다시 읽어도 같은 텍스트가 오니 재시도를 유도하지 않습니다."""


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
    return _clip(
        f"## 요약\n{snapshot.summary.overview}\n\n"
        f"## 액션아이템\n{snapshot.summary.action_items}\n\n"
        f"## 인사이트\n{snapshot.summary.insights}",
        MAX_SUMMARY_CHARS,
    )


def _clip(text: str, limit: int) -> str:
    """요약이 길어도 전사를 밀어내지 못하게 뒤를 자릅니다. 행 단위입니다.

    붙이는 문구가 매번 같아야 같은 노트가 매 턴 같은 텍스트로 실립니다.
    """
    if len(text) <= limit:
        return text
    kept: list[str] = []
    used = 0
    for line in text.splitlines():
        if used + len(line) + 1 <= limit:
            kept.append(line)
            used += len(line) + 1
            continue
        # 남은 자리가 조각을 남길 만하거나 아직 한 행도 못 담았으면 글자로 자릅니다.
        # 통째로 버리면 개행 없이 이어 쓴 인사이트가 자리를 남겨 둔 채 0자로 갑니다.
        room = limit - used
        if room >= MIN_CLIPPED_TAIL or not kept:
            head = line[:room]
            if head:
                kept.append(head)
        break
    return "\n".join(kept) + SUMMARY_CLIPPED


def _transcript(snapshot: NoteSnapshot) -> str:
    return "\n".join(line.text for line in snapshot.lines) or NO_TRANSCRIPT
