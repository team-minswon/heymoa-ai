"""노트를 모델이 읽는 텍스트로 옮깁니다."""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBriefDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    WorkspaceNotesDto,
)
from heymoa.application.services.chat.chat_references import ChatReferences

__all__ = [
    "TRANSCRIPT_WITHHELD",
    "index",
    "index_unavailable",
    "project_label",
    "saved_summary",
    "scoped_index",
]

TRANSCRIPT_WITHHELD = "chat/notes/transcript_withheld"
"""저장 요약만 읽었다는 안내의 문구 이름입니다."""

LEAD_LINES = 2
"""색인에 싣는 요약 첫머리의 줄 수입니다."""

MIN_CLIPPED_TAIL = 100
"""행 중간에서 잘라 남길 조각의 최소 길이입니다. 이보다 짧으면 그 행을 통째로 뺍니다."""


def index_unavailable(phrases: Mapping[str, str]) -> str:
    """목록을 못 읽은 턴의 목록 자리입니다."""
    return f"{phrases['chat/notes/index_title']}\n\n{phrases['chat/notes/index_unavailable']}"


def saved_summary(
    summary: NoteSummaryDto | None, summary_chars: int, phrases: Mapping[str, str]
) -> str:
    """회의 상태를 조회하지 않고 저장 요약과 실제 노출 범위를 옮깁니다."""
    if summary is None:
        return phrases["chat/notes/saved_summary_missing"]
    return _clip(_summary_text(summary, phrases), summary_chars, phrases)


def scoped_index(
    snapshots: Sequence[NoteSnapshotDto],
    found: WorkspaceNotesDto | None,
    references: ChatReferences,
    lead_chars: int,
    phrases: Mapping[str, str],
    unavailable_note_ids: Sequence[str] = (),
) -> str:
    """범위에 붙은 회의록의 색인을 만듭니다. 번호·제목·날짜·상태와 요약 첫머리만 싣습니다."""
    if not snapshots and not unavailable_note_ids:
        return ""
    dates = {each.note_id: each.created_at[:10] for each in found.notes} if found else {}
    available = [
        f"### [{references.named(references.notes.label_of(each.note_id), each.title)}] {each.title} "
        f"({', '.join(part for part in (dates.get(each.note_id, ''), each.status) if part)})\n"
        f"{_lead(each, lead_chars, phrases)}"
        for each in snapshots
    ]
    unavailable = [
        f"### [{references.notes.label_of(note_id)}] {phrases['chat/notes/note_unavailable']}"
        for note_id in unavailable_note_ids
    ]
    head = f"{phrases['chat/notes/scope_title']}\n{phrases['chat/notes/scoped_index_note']}\n\n"
    return head + "\n\n".join([*available, *unavailable])


def _lead(snapshot: NoteSnapshotDto, chars: int, phrases: Mapping[str, str]) -> str:
    """요약의 앞 몇 줄을 돌려줍니다. 잘랐으면 말줄임표를 붙입니다."""
    if snapshot.summary is None:
        ended = snapshot.status is MeetingStatus.ENDED
        return phrases["chat/notes/summary_pending" if ended else "chat/notes/no_summary"]
    lines = [line for line in snapshot.summary.overview.splitlines() if line.strip()]
    lead = "\n".join(lines[:LEAD_LINES])
    clipped = len(lines) > LEAD_LINES or len(lead) > chars
    return (lead[:chars] + "…" if clipped else lead) or phrases["chat/notes/empty_overview"]


def index(notes: WorkspaceNotesDto, references: ChatReferences, phrases: Mapping[str, str]) -> str:
    """목록을 프로젝트로 묶어 한 줄씩 싣습니다."""
    title = phrases["chat/notes/index_title"]
    if not notes.notes:
        return f"{title}\n\n{phrases['chat/notes/index_empty']}"
    no_project = phrases["chat/notes/no_project"]
    grouped: dict[tuple[str, str], list[NoteBriefDto]] = {}
    for each in notes.notes:
        grouped.setdefault((each.project_id, each.project_title or no_project), []).append(each)
    blocks = [
        f"## {_project_heading(project_id, project, references)}\n"
        + "\n".join(_index_line(each, references, phrases) for each in members)
        for (project_id, project), members in grouped.items()
    ]
    return f"{title}\n\n" + "\n\n".join(blocks)


def project_label(project_id: str, references: ChatReferences) -> str:
    """선택 프로젝트 줄과 목록 소제목에 쓰는 프로젝트 표기를 만듭니다."""
    return f"[{references.projects.label_of(project_id)}]"


def _project_heading(project_id: str, title: str, references: ChatReferences) -> str:
    if not project_id:
        return title
    references.named(references.projects.label_of(project_id), title)
    return f"{project_label(project_id, references)} {title}"


def _index_line(each: NoteBriefDto, references: ChatReferences, phrases: Mapping[str, str]) -> str:
    summary = phrases[
        "chat/notes/with_summary" if each.has_summary else "chat/notes/without_summary"
    ]
    return (
        f"- [{references.named(references.notes.label_of(each.note_id), each.title)}] "
        f"{each.title} ({each.created_at[:10]}, {each.status}, {summary})"
    )


def _summary_text(summary: NoteSummaryDto, phrases: Mapping[str, str]) -> str:
    return "\n\n".join(
        f"## {phrases[f'chat/notes/{key}']}\n{text}"
        for key, text in (
            ("overview", summary.overview),
            ("action_items", summary.action_items),
            ("decisions", summary.decisions),
        )
        if text
    )


def _clip(text: str, limit: int, phrases: Mapping[str, str]) -> str:
    """요약이 전사를 밀어내지 않게 뒤를 행 단위로 자릅니다."""
    if len(text) <= limit:
        return text
    kept: list[str] = []
    used = 0
    for line in text.splitlines():
        if used + len(line) + 1 <= limit:
            kept.append(line)
            used += len(line) + 1
            continue
        room = limit - used
        if room >= MIN_CLIPPED_TAIL or not kept:
            head = line[:room]
            if head:
                kept.append(head)
        break
    return "\n".join(kept) + "\n\n" + phrases["chat/notes/summary_clipped"]
