"""명제를 모델이 읽는 텍스트로 옮깁니다.

명제 검색 결과와 `proposal_open` 의 이력이 같은 줄 모양을 써서, 검색에서 고른 명제가 열었을 때
같은 말로 보입니다.
"""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.notes import NoteProposalDto, ProposalRevisionDto, SpokenLineDto
from heymoa.application.services.chat.chat_references import ChatReferences, ProposalHandle
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.rendering.transcripts import stamp

__all__ = [
    "found_proposals",
    "history",
    "kind_label",
    "revision_line",
]


def kind_label(kind: ProposalKind, phrases: Mapping[str, str]) -> str:
    return phrases[f"chat/proposals/kind/{kind.value}"]


type Window = tuple[tuple[int, int], tuple[SpokenLineDto, ...] | None]
"""인용 구간 `(첫 좌표, 끝 좌표)` 와 그 전사입니다. 전사가 `None` 이면 못 읽은 구간입니다."""


def found_proposals(
    found: Sequence[tuple[str, Sequence[NoteProposalDto]]],
    titles: Mapping[str, str],
    references: ChatReferences,
    content_chars: int,
    phrases: Mapping[str, str],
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
                *(
                    _map_line(note_id, each, references, content_chars, phrases)
                    for each in proposals
                ),
            )
        )
        for note_id, proposals in found
    )


def _map_line(
    note_id: str,
    proposal: NoteProposalDto,
    references: ChatReferences,
    content_chars: int,
    phrases: Mapping[str, str],
) -> str:
    label = references.proposals.label_of(ProposalHandle(note_id, proposal.proposal_id))
    latest = proposal.latest
    head = _first_line(latest.content, content_chars)
    kind = kind_label(latest.kind, phrases)
    references.proposal_titles[label] = f"{kind} ‘{head}’"
    revision = phrases["chat/proposals/revision"].format(revision=latest.revision)
    return f"- [{label}] {kind} · {_status_label(latest, phrases)} · {head} · {revision}"


def history(
    head: str, proposal: NoteProposalDto, windows: Sequence[Window], phrases: Mapping[str, str]
) -> str:
    """명제 하나의 판 이력과 인용 발화 앞뒤 전사입니다. 이력은 오래된 판부터이고 마지막이 지금 기준입니다.

    Args:
        head: 첫 줄. 명제 번호와 회의를 가리킵니다.
    """
    cited = {at for each in proposal.revisions for at in each.cited_sequences}
    parts = [
        head,
        phrases["chat/proposals/history_title"],
        *(revision_line(each, phrases) for each in proposal.revisions),
    ]
    if windows:
        parts += ["", phrases["chat/proposals/windows_title"]]
        for (first, last), lines in windows:
            if lines is None:
                parts.append(f"#{first}~#{last} {phrases['chat/proposals/window_unavailable']}")
            else:
                parts += [_window_line(line, line.sequence in cited, phrases) for line in lines]
    return "\n".join(parts)


def revision_line(revision: ProposalRevisionDto, phrases: Mapping[str, str]) -> str:
    """판 하나의 이력 줄입니다. 내용은 자르지 않습니다."""
    cited = ", ".join(f"#{at}" for at in revision.cited_sequences)
    note = phrases["chat/proposals/cites"].format(cited=cited) if cited else ""
    number = phrases["chat/proposals/revision"].format(revision=revision.revision)
    return f"- {number} · {_status_label(revision, phrases)} · {revision.content}{note}"


def _window_line(line: SpokenLineDto, cited: bool, phrases: Mapping[str, str]) -> str:
    spoken = f"{line.speaker}: {line.text}" if line.speaker else line.text
    mark = phrases["chat/proposals/cited"] if cited else ""
    return f"#{line.sequence} [{stamp(line.start_ms)}] {spoken}{mark}"


def _status_label(revision: ProposalRevisionDto, phrases: Mapping[str, str]) -> str:
    if revision.status is ProposalStatus.OPEN or revision.close_reason is None:
        return phrases["chat/proposals/open"]
    return phrases[f"chat/proposals/closed/{revision.close_reason.value}"]


def _first_line(text: str, chars: int) -> str:
    line = text.strip().split("\n", 1)[0]
    return line if len(line) <= chars else line[:chars] + "…"
