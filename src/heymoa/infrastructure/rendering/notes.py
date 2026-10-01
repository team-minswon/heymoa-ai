"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 다른 쪽이 그쪽을 물게 되고,
같은 노트가 도구로 읽힐 때와 컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteBrief,
    NoteSnapshot,
    Passage,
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
    "PASSAGES_FOUND",
    "PASSAGES_OMITTED",
    "SCOPED_INDEX_NOTE",
    "SUMMARY_PENDING",
    "NO_TRANSCRIPT",
    "SUMMARY_CLIPPED",
    "note_outline",
    "found_passages",
    "transcript_withheld",
    "index",
    "project_label",
    "scoped_index",
]

NO_TRANSCRIPT = "(전사가 아직 없습니다)"
NO_SUMMARY = "이 회의는 아직 진행 중이라 요약이 없습니다."
SUMMARY_PENDING = "이 회의는 끝났지만 요약이 아직 없습니다."
EMPTY_INDEX = "# 워크스페이스 노트 목록\n\n(아직 노트가 없습니다)"
INDEX_UNAVAILABLE = "# 워크스페이스 노트 목록\n\n(지금은 목록을 읽지 못했습니다. 목록에 있어야 할 회의록은 확인하지 못한 것으로 답합니다)"
NOTE_UNAVAILABLE = "(지금은 이 회의록을 읽지 못했습니다)"
NO_PROJECT = "(프로젝트 없음)"
SCOPED_INDEX_NOTE = (
    "(색인입니다. 요약은 첫머리만 실었고 전사는 싣지 않았습니다. "
    "분석 전문은 meeting_summary 로 읽고, 발언은 transcripts_search 에 notes 로 그 회의를 주어 찾습니다)"
)
LEAD_LINES = 2
"""색인에 싣는 요약 첫머리의 줄 수입니다. 글자 상한은 정책(`index_summary_chars`)이 갖습니다."""

MIN_CLIPPED_TAIL = 100
"""행 중간에서 잘라 남길 조각의 최소 길이입니다. 이보다 짧으면 그 행을 통째로 뺍니다."""

SUMMARY_CLIPPED = "\n\n(요약은 여기까지가 전부입니다)"
"""다시 읽어도 같은 텍스트가 오니 재시도를 유도하지 않습니다."""

LATER_WINS = "같은 것에 대한 말이 여러 번이면 나중 것이 지금 기준입니다."
TRANSCRIPT_WITHHELD = (
    "이 회의의 분석(요약·액션아이템·결정사항)입니다. 전사({chars}자)는 싣지 않았습니다. "
    "누가 무엇을 말했는지는 transcripts_search 에 notes 로 이 회의 번호를 주어 찾습니다."
)
PASSAGES_FOUND = "질의에 맞는 대목과 그 앞뒤 줄을 회의마다 시간순으로 실었습니다. " + LATER_WINS
PASSAGES_OMITTED = (
    "글자 상한에 걸려 {count}개 대목은 싣지 않았습니다. 일부만 본 것이니, 질의를 좁히거나 "
    "notes 로 회의를 좁혀 다시 찾습니다."
)
PASSAGE_GAP = "…"
"""떨어진 대목 사이에 두는 줄입니다. 사이에 실리지 않은 발언이 있다는 표시입니다."""


def note_outline(snapshot: NoteSnapshot, summary_chars: int) -> str:
    """제목과 요약만입니다. 전사는 회의가 짧아도 싣지 않고 질의로 찾습니다."""
    return f"# {snapshot.title}\n\n{_summary(snapshot, summary_chars)}"


def transcript_withheld(snapshot: NoteSnapshot) -> str:
    """전사를 안 실었다는 안내입니다. 길이를 밝혀 모델이 일부만 본 것을 압니다."""
    return TRANSCRIPT_WITHHELD.format(chars=len(_transcript(snapshot)))


def found_passages(
    groups: Sequence[tuple[NoteBrief, Sequence[Passage]]], references: ChatReferences
) -> str:
    """회의마다 번호·제목·날짜를 머리에 달고 찾은 대목을 시간순으로 싣습니다.

    대목은 앞뒤 줄을 달고 오므로 「그걸로 하죠」 같은 맞장구가 무엇을 받는지 보입니다. 발화 시각이 있는
    회의면 줄마다 시각을 답니다. 떨어진 대목 사이에는 `…` 줄을 둡니다.
    """
    return "\n\n".join(_passage_block(brief, passages, references) for brief, passages in groups)


def _passage_block(
    brief: NoteBrief, passages: Sequence[Passage], references: ChatReferences
) -> str:
    timed = any(line.start_ms for passage in passages for line in passage.lines)
    date = f" ({brief.created_at[:10]})" if brief.created_at else ""
    head = f"### [{references.notes.label_of(brief.note_id)}] {brief.title}{date}"
    blocks = [
        "\n".join(_passage_line(line, timed) for line in passage.lines) for passage in passages
    ]
    return f"{head}\n" + f"\n{PASSAGE_GAP}\n".join(blocks)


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


def _lead(snapshot: NoteSnapshot, chars: int) -> str:
    """요약의 앞 몇 줄입니다. 잘랐으면 말줄임표로 표시합니다 — 전문은 도구로 읽을 수 있습니다."""
    if snapshot.summary is None:
        return SUMMARY_PENDING if snapshot.status is MeetingStatus.ENDED else NO_SUMMARY
    lines = [line for line in snapshot.summary.overview.splitlines() if line.strip()]
    lead = "\n".join(lines[:LEAD_LINES])
    clipped = len(lines) > LEAD_LINES or len(lead) > chars
    return (lead[:chars] + "…" if clipped else lead) or "(요약 개요가 비어 있습니다)"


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


def _passage_line(line: SpokenLine, timed: bool) -> str:
    return f"[{_clock(line.start_ms)}] {_line(line)}" if timed else _line(line)


def _clock(start_ms: int) -> str:
    minutes, seconds = divmod(start_ms // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def _line(line: SpokenLine) -> str:
    return f"{line.speaker}: {line.text}" if line.speaker else line.text
