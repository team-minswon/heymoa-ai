"""명제를 모델이 읽는 텍스트로 옮깁니다.

리트리버의 지도와 `proposal_open` 의 이력이 같은 줄 모양을 써서, 지도에서 고른 명제가 열었을 때
같은 말로 보입니다.
"""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.notes import NoteProposal, NoteProposals, ProposalRevision, SpokenLine
from heymoa.application.services.chat_references import ChatReferences, ProposalHandle
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.rendering.transcripts import stamp

__all__ = [
    "KIND_LABELS",
    "MAP_UNAVAILABLE",
    "found_proposals",
    "history",
    "proposal_map",
    "revision_line",
]

KIND_LABELS: Mapping[ProposalKind, str] = {
    ProposalKind.AGENDA: "안건",
    ProposalKind.DECISION: "결정",
    ProposalKind.ACTION_ITEM: "할 일",
    ProposalKind.ISSUE: "이슈",
    ProposalKind.QUESTION: "질문",
    ProposalKind.STATUS_REPORT: "현황",
    ProposalKind.INSIGHT: "인사이트",
}

_CLOSED: Mapping[CloseReason, str] = {
    CloseReason.RETRACTED: "닫힘(철회)",
    CloseReason.RESOLVED: "닫힘(해결)",
}

MAP_HEADER = (
    "# 명제 지도\n"
    "회의 중에 정리된 결정·할 일·이슈입니다. 줄마다 지금 기준인 최신 판이고, "
    "판 이력과 인용 발화는 proposal_open 으로 엽니다."
)
MAP_UNAVAILABLE = "(명제를 지금 읽지 못했습니다)"
WINDOW_UNAVAILABLE = "(이 구간의 전사를 지금 읽지 못했습니다)"

type Window = tuple[tuple[int, int], tuple[SpokenLine, ...] | None]
"""인용 구간 `(첫 좌표, 끝 좌표)` 와 그 전사입니다. 전사가 `None` 이면 못 읽은 구간입니다."""


def proposal_map(
    found: Sequence[tuple[str, NoteProposals | None]],
    titles: Mapping[str, str],
    references: ChatReferences,
    max_items: int,
    content_chars: int,
) -> str:
    """범위 회의마다 명제를 한 줄씩 싣습니다. 명제가 없는 회의는 빼고, 못 읽은 회의는 그렇다고 씁니다.

    Args:
        found: 범위 순서의 `(회의 id, 명제)`. 명제가 `None` 이면 읽지 못한 회의입니다.
        titles: 회의 id → 제목.
        max_items: 범위 전체에 싣는 명제 수. 넘으면 실은 수와 전체 수를 밝힙니다.
    """
    blocks: list[str] = []
    room = max_items
    for note_id, proposals in found:
        if proposals is not None and not proposals.proposals:
            continue
        head = f"## [{references.notes.label_of(note_id)}] {titles.get(note_id, '')}"
        if proposals is None:
            blocks.append(f"{head}\n{MAP_UNAVAILABLE}")
            continue
        shown = proposals.proposals[: max(room, 0)]
        room -= len(shown)
        lines = (_map_line(note_id, each, references, content_chars) for each in shown)
        blocks.append("\n".join((head, *lines)))
    if not blocks:
        return ""
    total = sum(len(each.proposals) for _, each in found if each is not None)
    if total > max_items:
        blocks.append(
            f"(명제 {total}개 중 {max_items}개만 실었습니다. 나머지는 전사 검색으로 찾습니다)"
        )
    return "\n\n".join((MAP_HEADER, *blocks))


def found_proposals(
    found: Sequence[tuple[str, Sequence[NoteProposal]]],
    titles: Mapping[str, str],
    references: ChatReferences,
    content_chars: int,
) -> str:
    """검색이 찾은 명제를 회의마다 묶어 지도와 같은 줄 모양으로 싣습니다. 관련도가 높은 회의가 앞입니다.

    Args:
        found: `(회의 id, 그 회의에서 찾은 명제)`. 명제는 관련도 순입니다.
        titles: 회의 id → 제목.
    """
    return "\n\n".join(
        "\n".join(
            (
                f"## [{references.notes.label_of(note_id)}] {titles.get(note_id, '')}",
                *(_map_line(note_id, each, references, content_chars) for each in proposals),
            )
        )
        for note_id, proposals in found
    )


def _map_line(
    note_id: str, proposal: NoteProposal, references: ChatReferences, content_chars: int
) -> str:
    label = references.proposals.label_of(ProposalHandle(note_id, proposal.proposal_id))
    latest = proposal.latest
    head = _first_line(latest.content, content_chars)
    references.proposal_titles[label] = f"{KIND_LABELS[latest.kind]} ‘{head}’"
    changed = len(proposal.revisions) - 1
    tail = f" · {changed}번 바뀜" if changed else ""
    return f"- [{label}] {KIND_LABELS[latest.kind]} · {_status_label(latest)} · {head}{tail}"


def history(head: str, proposal: NoteProposal, windows: Sequence[Window]) -> str:
    """명제 하나의 판 이력과 인용 발화 앞뒤 전사입니다. 이력은 오래된 판부터이고 마지막이 지금 기준입니다.

    Args:
        head: 첫 줄. 명제 번호와 회의를 가리킵니다.
    """
    cited = {at for each in proposal.revisions for at in each.cited_sequences}
    parts = [
        head,
        "## 판 이력 (오래된 판부터, 마지막 판이 지금 기준)",
        *(revision_line(each) for each in proposal.revisions),
    ]
    if windows:
        parts += ["", "## 인용 발화 앞뒤 전사"]
        for (first, last), lines in windows:
            if lines is None:
                parts.append(f"#{first}~#{last} {WINDOW_UNAVAILABLE}")
            else:
                parts += [_window_line(line, line.sequence in cited) for line in lines]
    return "\n".join(parts)


def revision_line(revision: ProposalRevision) -> str:
    """판 하나의 이력 줄입니다. 내용은 자르지 않습니다."""
    cited = ", ".join(f"#{at}" for at in revision.cited_sequences)
    note = f" (인용 {cited})" if cited else ""
    return f"- {revision.revision}판 · {_status_label(revision)} · {revision.content}{note}"


def _window_line(line: SpokenLine, cited: bool) -> str:
    spoken = f"{line.speaker}: {line.text}" if line.speaker else line.text
    return f"#{line.sequence} [{stamp(line.start_ms)}] {spoken}" + (" (인용)" if cited else "")


def _status_label(revision: ProposalRevision) -> str:
    if revision.status is ProposalStatus.OPEN or revision.close_reason is None:
        return "열림"
    return _CLOSED[revision.close_reason]


def _first_line(text: str, chars: int) -> str:
    line = text.strip().split("\n", 1)[0]
    return line if len(line) <= chars else line[:chars] + "…"
