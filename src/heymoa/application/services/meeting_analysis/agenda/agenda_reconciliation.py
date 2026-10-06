"""여러 처리 단위로 나뉜 안건의 조각 결론을 대조한 판정을 조각 해석에 반영합니다. 모델 호출은 없습니다.

조각은 서로를 못 보고 해석돼 같은 대상에 다른 결론을 낼 수 있습니다. 대조가 "앞 결론이 뒤 결론으로
바뀌었다" 고 판정하면 앞 결론을 결론에서 빼고, 바뀐 경위 문장이 있으면 그 조각의 설명에 남깁니다.
뒤 결론이 이기는 것은 나중 발화가 최종이라는 회의의 규칙입니다. 틀린 판정 항목은 그 항목만 버립니다.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.agenda import (
    ConclusionChangeDraftDto,
    ReconciliationDraftDto,
    ReconciliationInputDto,
)
from heymoa.application.dto.meeting_analysis.summary import SummarySentenceDto
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import (
    AgendaReading,
    display_text,
)
from heymoa.application.services.meeting_analysis.agenda.agendas import Agendas, ProposalTimeline

__all__ = [
    "Reconciliation",
    "apply_reconciliation",
    "build_reconciliation_input",
    "split_agendas",
]


@dataclass(frozen=True, slots=True)
class Reconciliation:
    pieces: tuple[AgendaReading, ...]
    """대조를 반영한 조각 해석입니다. 받은 조각 순서 그대로입니다."""
    changed: int
    """결론에서 뺀 앞 결론 수입니다."""
    dropped: int
    """버린 판정 항목 수입니다."""


def split_agendas(agendas: Agendas, readings: Sequence[AgendaReading]) -> tuple[int, ...]:
    """결론이 둘 이상의 처리 단위에서 나온 안건 순번입니다. 대조할 자리가 이 안건들뿐입니다."""
    concluded = Counter(
        unit.agenda
        for unit, reading in zip(agendas.units, readings, strict=True)
        if reading.conclusions
    )
    return tuple(sorted(agenda for agenda, pieces in concluded.items() if pieces > 1))


def build_reconciliation_input(
    pieces: Sequence[AgendaReading], timeline: ProposalTimeline
) -> ReconciliationInputDto:
    """조각 결론을 근거 명제를 마지막으로 다룬 순서로 늘어놓습니다. 같으면 조각 순입니다."""
    conclusions = [(index, s) for index, piece in enumerate(pieces) for s in piece.conclusions]
    conclusions.sort(key=lambda item: timeline.last_key(item[1].proposals))
    return ReconciliationInputDto(tuple(conclusions))


def apply_reconciliation(
    draft: ReconciliationDraftDto,
    request: ReconciliationInputDto,
    pieces: Sequence[AgendaReading],
) -> Reconciliation:
    """판정마다 앞 결론을 빼고 경위 문장을 그 조각 설명 끝에 붙입니다.

    번호는 `request` 의 결론 순서입니다. 번호가 범위 밖이거나, 앞이 뒤보다 늦지 않거나, 두 결론이 같은
    조각에 있거나, 경위 문장이 비면 버리고 셉니다. 같은 앞 결론을 여러 항목이
    가리키면 가장 뒤 결론과의 짝만 남기고 나머지를 버립니다. 경위는 최종 결론까지 바뀐 것이어야 합니다.
    """
    where = list(request.conclusions)
    removed: dict[int, SummarySentenceDto] = {}
    dropped = 0
    for change in sorted(draft.changes, key=lambda c: c.later, reverse=True):
        note = _note(change, where) if _is_valid(change, where) else None
        if note is None or change.earlier in removed:
            dropped += 1
            continue
        removed[change.earlier] = note
    numbered: list[list[tuple[int, SummarySentenceDto]]] = [[] for _ in pieces]
    for n, (owner, sentence) in enumerate(where, start=1):
        numbered[owner].append((n, sentence))
    revised = tuple(
        _revise(piece, mine, removed) for piece, mine in zip(pieces, numbered, strict=True)
    )
    return Reconciliation(revised, len(removed), dropped)


def _is_valid(
    change: ConclusionChangeDraftDto, where: list[tuple[int, SummarySentenceDto]]
) -> bool:
    """대조 대상은 서로 못 본 다른 조각의 결론이고, 번호가 큰 쪽이 나중까지 다룬 결론입니다."""
    if not 1 <= change.earlier < change.later <= len(where):
        return False
    return where[change.earlier - 1][0] != where[change.later - 1][0]


def _note(
    change: ConclusionChangeDraftDto, where: list[tuple[int, SummarySentenceDto]]
) -> SummarySentenceDto | None:
    """경위 문장의 근거는 앞뒤 두 결론의 명제입니다. 글이 남지 않으면 경위 없이 결론을 빼지 않도록 없음입니다."""
    text = display_text(change.note)
    if not text:
        return None
    earlier, later = where[change.earlier - 1][1], where[change.later - 1][1]
    return SummarySentenceDto(text, tuple(dict.fromkeys((*earlier.proposals, *later.proposals))))


def _revise(
    piece: AgendaReading,
    mine: list[tuple[int, SummarySentenceDto]],
    removed: dict[int, SummarySentenceDto],
) -> AgendaReading:
    """`mine` 은 이 조각 결론의 대조 번호와 문장입니다. 대조 번호는 마지막으로 다룬 순서라, 남은 결론과
    경위는 번호 순이 아니라 조각의 원래 결론 순서로 둡니다."""
    pending = [(s, note) for n, s in mine if (note := removed.get(n)) is not None]
    if not pending:
        return piece
    kept: list[SummarySentenceDto] = []
    notes: list[SummarySentenceDto] = []
    for sentence in piece.conclusions:
        match = next((i for i, (s, _) in enumerate(pending) if s == sentence), None)
        if match is None:
            kept.append(sentence)
        else:
            notes.append(pending.pop(match)[1])
    return replace(piece, description=(*piece.description, *notes), conclusions=tuple(kept))
