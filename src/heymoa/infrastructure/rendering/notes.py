"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 다른 쪽이 그쪽을 물게 되고,
같은 노트가 도구로 읽힐 때와 컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBrief,
    NoteSnapshot,
    SpokenLine,
    WorkspaceNotes,
)
from heymoa.application.services.chat_references import ChatReferences

__all__ = [
    "EMPTY_INDEX",
    "INDEX_UNAVAILABLE",
    "NOTE_UNAVAILABLE",
    "NO_PROJECT",
    "NO_SUMMARY",
    "SCOPED_INDEX_NOTE",
    "SUMMARY_PENDING",
    "TRANSCRIPT_OMITTED",
    "NO_TRANSCRIPT",
    "SUMMARY_CLIPPED",
    "fits_whole",
    "note",
    "index",
    "project_label",
    "scoped",
    "scoped_index",
]

NO_TRANSCRIPT = "(전사가 아직 없습니다)"
TRANSCRIPT_HEADER = "## 전사"
NO_SUMMARY = "이 회의는 아직 진행 중이라 요약이 없습니다."
SUMMARY_PENDING = "이 회의는 끝났지만 요약이 아직 없습니다."
TRANSCRIPT_OMITTED = "(전사가 길어 싣지 않았습니다. 발언 내용은 전사 검색으로 찾습니다)"
EMPTY_INDEX = "# 워크스페이스 노트 목록\n\n(아직 노트가 없습니다)"
INDEX_UNAVAILABLE = "# 워크스페이스 노트 목록\n\n(지금은 목록을 읽지 못했습니다. 목록에 있어야 할 회의록은 확인하지 못한 것으로 답합니다)"
NOTE_UNAVAILABLE = "(지금은 이 회의록을 읽지 못했습니다)"
NO_PROJECT = "(프로젝트 없음)"
SCOPED_INDEX_NOTE = (
    "(색인입니다. 요약은 첫머리만 실었고 전사는 싣지 않았습니다. "
    "요약 전문과 발언은 notes_read 로 읽거나 전사 검색으로 찾습니다)"
)
LEAD_LINES = 2
"""색인에 싣는 요약 첫머리의 줄 수입니다. 글자 상한은 정책(`index_summary_chars`)이 갖습니다."""

MIN_CLIPPED_TAIL = 100
"""행 중간에서 잘라 남길 조각의 최소 길이입니다. 이보다 짧으면 그 행을 통째로 뺍니다."""

SUMMARY_CLIPPED = "\n\n(요약은 여기까지가 전부입니다)"
"""다시 읽어도 같은 텍스트가 오니 재시도를 유도하지 않습니다."""


def note(snapshot: NoteSnapshot, summary_chars: int) -> str:
    """제목, 요약, 전사 순서입니다. 자라는 것이 맨 뒤여야 프롬프트 캐시가 삽니다."""
    summary = _summary(snapshot, summary_chars)
    return f"# {snapshot.title}\n\n{summary}\n\n{TRANSCRIPT_HEADER}\n{_transcript(snapshot)}"


def scoped(
    snapshots: Sequence[NoteSnapshot],
    references: ChatReferences,
    summary_chars: int,
    transcript_chars: int,
    unavailable_note_ids: Sequence[str] = (),
) -> str:
    """범위에 붙은 회의록입니다. **요약은 통째로, 전사는 상한 안이면 통째로, 넘으면 검색으로.**

    전사를 늘 실으면 회의록 수만큼 곱해져 예산을 넘깁니다(전사에는 상한이 없습니다).
    그렇다고 늘 빼면 짧은 회의는 근거가 손에 있는데도 모델이 "확인할 수 없다" 고 답합니다.
    어느 쪽인지는 크기가 정하므로 코드가 고르고, 그 사실을 블록에 적습니다.

    **제목 옆에 번호를 답니다.** 없으면 모델이 도구를 부를 때 목록 블록을 제목으로 되짚어야
    하고, 동명 회의록이면 그 되짚기가 엉뚱한 것을 집습니다. 표기는 [_index_line] 과 같습니다 --
    같은 노트가 두 블록에서 다른 모양이면 둘을 같은 것으로 못 읽습니다.
    """
    if not snapshots and not unavailable_note_ids:
        return ""
    available = [
        f"### [{references.notes.label_of(each.note_id)}] {each.title}\n"
        f"{_summary(each, summary_chars)}\n\n{_scoped_transcript(each, transcript_chars)}"
        for each in snapshots
    ]
    unavailable = [
        f"### [{references.notes.label_of(note_id)}] {NOTE_UNAVAILABLE}"
        for note_id in unavailable_note_ids
    ]
    return "# 이 질문의 범위\n\n" + "\n\n".join([*available, *unavailable])


def scoped_index(
    snapshots: Sequence[NoteSnapshot],
    found: WorkspaceNotes | None,
    references: ChatReferences,
    lead_chars: int,
    unavailable_note_ids: Sequence[str] = (),
) -> str:
    """범위에 붙은 회의록의 색인입니다. 번호·제목·날짜·상태와 요약 첫머리만 싣습니다.

    번호를 [scoped] 와 같은 순서로 매깁니다. 근거 방식을 바꿔도 같은 회의록이 같은 번호여야
    지난 턴의 표식과 도구 인자가 이어집니다. 날짜는 목록(`found`)에서 옵니다. 목록을 못 읽었으면 뺍니다.
    """
    if not snapshots and not unavailable_note_ids:
        return ""
    dates = {each.note_id: each.created_at[:10] for each in found.notes} if found else {}
    available = [
        f"### [{references.notes.label_of(each.note_id)}] {each.title} "
        f"({', '.join(part for part in (dates.get(each.note_id, ''), each.status) if part)})\n"
        f"{_lead(each, lead_chars)}"
        for each in snapshots
    ]
    unavailable = [
        f"### [{references.notes.label_of(note_id)}] {NOTE_UNAVAILABLE}"
        for note_id in unavailable_note_ids
    ]
    return f"# 이 질문의 범위\n{SCOPED_INDEX_NOTE}\n\n" + "\n\n".join([*available, *unavailable])


def fits_whole(
    snapshots: Sequence[NoteSnapshot], summary_chars: int, transcript_chars: int
) -> bool:
    """요약 합과 전사 합이 각 상한 안인가. 그러면 [scoped] 가 자르거나 빼는 것 없이 싣습니다."""
    summaries = sum(len(_summary_text(each)) for each in snapshots)
    transcripts = sum(len(_transcript(each)) for each in snapshots)
    return summaries <= summary_chars and transcripts <= transcript_chars


def _lead(snapshot: NoteSnapshot, chars: int) -> str:
    """요약의 앞 몇 줄입니다. 잘랐으면 말줄임표로 표시합니다 — 전문은 도구로 읽을 수 있습니다."""
    if snapshot.summary is None:
        return SUMMARY_PENDING if snapshot.status is MeetingStatus.ENDED else NO_SUMMARY
    lines = [line for line in snapshot.summary.overview.splitlines() if line.strip()]
    lead = "\n".join(lines[:LEAD_LINES])
    clipped = len(lines) > LEAD_LINES or len(lead) > chars
    return (lead[:chars] + "…" if clipped else lead) or "(요약 개요가 비어 있습니다)"


def _scoped_transcript(snapshot: NoteSnapshot, transcript_chars: int) -> str:
    text = _transcript(snapshot)
    if len(text) > transcript_chars:
        return TRANSCRIPT_OMITTED
    return f"{TRANSCRIPT_HEADER}\n{text}"


def index(notes: WorkspaceNotes, references: ChatReferences) -> str:
    """목록 한 줄씩입니다. 본문은 도구가 필요할 때 읽습니다.

    **프로젝트로 묶습니다.** 사용자가 프로젝트 단위로 범위를 말하므로("결제 개편 쪽 얘기")
    모델도 같은 단위로 봐야 고르기가 쉽습니다. 회의록과 프로젝트 모두 번호를 받고, 도구는
    그 번호로 부릅니다.
    """
    if not notes.notes:
        return EMPTY_INDEX
    grouped: dict[tuple[str, str], list[NoteBrief]] = {}
    for each in notes.notes:
        grouped.setdefault((each.project_id, each.project_title or NO_PROJECT), []).append(each)
    blocks = [
        f"## {_project_heading(project_id, title, references)}\n"
        + "\n".join(_index_line(each, references) for each in members)
        for (project_id, title), members in grouped.items()
    ]
    return "# 워크스페이스 노트 목록\n\n" + "\n\n".join(blocks)


def project_label(project_id: str, references: ChatReferences) -> str:
    """선택 프로젝트 줄과 목록 소제목이 같은 표기를 씁니다."""
    return f"[{references.projects.label_of(project_id)}]"


def _project_heading(project_id: str, title: str, references: ChatReferences) -> str:
    return f"{project_label(project_id, references)} {title}" if project_id else title


def _index_line(each: NoteBrief, references: ChatReferences) -> str:
    return (
        f"- [{references.notes.label_of(each.note_id)}] {each.title} ({each.created_at[:10]}, "
        f"{each.status}, 요약 {'있음' if each.has_summary else '없음'})"
    )


def _summary(snapshot: NoteSnapshot, summary_chars: int) -> str:
    if snapshot.summary is None:
        return _summary_text(snapshot)
    return _clip(_summary_text(snapshot), summary_chars)


def _summary_text(snapshot: NoteSnapshot) -> str:
    if snapshot.summary is None:
        return SUMMARY_PENDING if snapshot.status is MeetingStatus.ENDED else NO_SUMMARY
    return (
        f"## 요약\n{snapshot.summary.overview}\n\n"
        f"## 액션아이템\n{snapshot.summary.action_items}\n\n"
        f"## 결정사항\n{snapshot.summary.decisions}"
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
    return "\n".join(_line(line) for line in snapshot.lines) or NO_TRANSCRIPT


def _line(line: SpokenLine) -> str:
    return f"{line.speaker}: {line.text}" if line.speaker else line.text
