"""명제를 모델이 읽는 텍스트로 옮깁니다.

리트리버의 지도와 `proposal_open` 의 이력이 같은 줄 모양을 써서, 지도에서 고른 명제가 열었을 때
같은 말로 보입니다.
"""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.notes import NoteProposal, NoteProposals, ProposalRevision
from heymoa.application.services.chat_references import ChatReferences, ProposalHandle
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = ["KIND_LABELS", "MAP_UNAVAILABLE", "proposal_map"]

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


def _status_label(revision: ProposalRevision) -> str:
    if revision.status is ProposalStatus.OPEN or revision.close_reason is None:
        return "열림"
    return _CLOSED[revision.close_reason]


def _first_line(text: str, chars: int) -> str:
    line = text.strip().split("\n", 1)[0]
    return line if len(line) <= chars else line[:chars] + "…"
