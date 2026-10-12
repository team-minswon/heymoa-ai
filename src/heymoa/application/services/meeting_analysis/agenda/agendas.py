"""확정한 안건으로 명제를 안건과 해석 처리 단위로 나눕니다. 모델 호출은 없습니다.

안건은 회의 뒤 확정(`settle_after_meeting`)이 정한 소속으로 묶고, 안건 안의 명제는 첫 인용 발화 순으로
늘어놓습니다. 소속은 연속 구간이 아니어도 되고 어느 안건에도 속하지 않는 명제는 안건에 놓지 않습니다.
상한을 넘는 안건은 나누지 않고 해석 호출의 처리 단위로만 고르게 나눕니다. 확정이 실패하면 개수로 자른
연속 구간으로 물러섭니다. 같은 입력이면 같은 출력입니다.
"""

from itertools import pairwise

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    AgendaSegment,
    AgendaUnit,
    ProposalTimeline,
)
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy

__all__ = ["build_agendas", "build_settled_agendas"]


def build_agendas(timeline: ProposalTimeline, policy: AgendaSummaryPolicy) -> Agendas:
    """확정한 안건이 없을 때 처음 다룬 순서를 상한마다 잘라 안건을 만듭니다. 하한보다 짧은 자투리는 앞 안건에 붙습니다.

    잘라 만든 안건은 server 에 새 안건(`ref`)으로 갑니다.
    """
    ordered = timeline.ordered
    count = len(ordered)
    cap = policy.max_unit_proposals
    starts = list(range(0, count, cap))
    if len(starts) > 1 and count - starts[-1] < policy.min_agenda_proposals:
        starts.pop()
    built: list[AgendaSegment] = []
    units: list[AgendaUnit] = []
    for ordinal, (start, end) in enumerate(pairwise([*starts, count]), 1):
        refs = tuple(p.reference for p in ordered[start:end])
        built.append(AgendaSegment(None, None, f"split-{ordinal}", False, refs))
        units.extend(AgendaUnit(ordinal, piece) for piece in _split_evenly(refs, cap))
    return Agendas(tuple(built), tuple(units), {p.reference: p for p in ordered}, timeline)


def build_settled_agendas(
    timeline: ProposalTimeline, settled: NoteAgendasDto, policy: AgendaSummaryPolicy
) -> Agendas:
    """확정한 안건 순서대로 안건을 만들고, 안건마다 처리 단위로 나눕니다."""
    order = {p.reference.id: n for n, p in enumerate(timeline.ordered)}
    by_id = {p.reference.id: p.reference for p in timeline.ordered}
    built: list[AgendaSegment] = []
    units: list[AgendaUnit] = []
    for ordinal, agenda in enumerate(settled.agendas, 1):
        members = sorted((p for p in agenda.proposal_ids if p in by_id), key=order.__getitem__)
        refs = tuple(by_id[p] for p in members)
        built.append(
            AgendaSegment(agenda.title, agenda.agenda_id, agenda.ref, agenda.completed, refs)
        )
        if refs:
            units.extend(
                AgendaUnit(ordinal, piece)
                for piece in _split_evenly(refs, policy.max_unit_proposals)
            )
    proposals = {p.reference: p for p in timeline.ordered}
    return Agendas(tuple(built), tuple(units), proposals, timeline)


def _split_evenly(
    refs: tuple[ProposalReferenceDto, ...], cap: int
) -> tuple[tuple[ProposalReferenceDto, ...], ...]:
    """상한을 넘으면 같은 크기로 고르게 나눕니다. 14 개는 12 + 2 가 아니라 7 + 7 입니다."""
    pieces = -(-len(refs) // cap)
    size = -(-len(refs) // pieces)
    return tuple(refs[i : i + size] for i in range(0, len(refs), size))
