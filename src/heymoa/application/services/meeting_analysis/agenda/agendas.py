"""확정한 안건의 소속과 순서를 옮깁니다. 모델 호출은 없습니다.

안건은 회의 뒤 확정(`settle_after_meeting`)이 정한 소속으로 묶고, 안건 안의 명제는 첫 인용 발화 순으로
늘어놓습니다. 소속은 연속 구간이 아니어도 되고 어느 안건에도 속하지 않는 명제는 안건에 놓지 않습니다.
확정이 없으면 개수로 자른 연속 구간으로 물러섭니다. 같은 입력이면 같은 출력입니다.
"""

from itertools import pairwise

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    AgendaSegment,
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
    cap = policy.fallback_agenda_proposals
    starts = list(range(0, count, cap))
    if len(starts) > 1 and count - starts[-1] < policy.min_agenda_proposals:
        starts.pop()
    built: list[AgendaSegment] = []
    for ordinal, (start, end) in enumerate(pairwise([*starts, count]), 1):
        refs = tuple(p.reference for p in ordered[start:end])
        built.append(AgendaSegment(None, None, f"split-{ordinal}", False, refs))
    return Agendas(tuple(built), {p.reference: p for p in ordered}, timeline)


def build_settled_agendas(timeline: ProposalTimeline, settled: NoteAgendasDto) -> Agendas:
    """확정한 안건을 나누지 않고 소속 명제의 첫 인용 발화 순서를 맞춥니다."""
    order = {p.reference.id: n for n, p in enumerate(timeline.ordered)}
    by_id = {p.reference.id: p.reference for p in timeline.ordered}
    built: list[AgendaSegment] = []
    for agenda in settled.agendas:
        members = sorted((p for p in agenda.proposal_ids if p in by_id), key=order.__getitem__)
        refs = tuple(by_id[p] for p in members)
        built.append(
            AgendaSegment(agenda.title, agenda.agenda_id, agenda.ref, agenda.completed, refs)
        )
    proposals = {p.reference: p for p in timeline.ordered}
    return Agendas(tuple(built), proposals, timeline)
