"""안건 연결이 비교할 현재·이전 안건과 알려진 앞 단계를 만듭니다."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaSketchDto,
    PriorNoteDto,
    PriorProposalDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import AgendaSegment
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.domain.value_objects.proposals.meeting_summary import CONCLUSION_KINDS
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus

__all__ = ["AgendaKey", "AgendaPoint", "current_points", "prior_points", "known_parents"]

type AgendaKey = tuple[Tsid, Tsid | None, str | None]


@dataclass(frozen=True, slots=True)
class AgendaPoint:
    note_id: Tsid
    agenda_id: Tsid | None
    ref: str | None
    sketch: AgendaSketchDto
    previous: AgendaKey | None = None

    def __post_init__(self) -> None:
        if (self.agenda_id is None) == (self.ref is None):
            raise ValueError("안건은 id와 ref 중 하나로 가리킵니다")

    @property
    def key(self) -> AgendaKey:
        return self.note_id, self.agenda_id, self.ref

    @property
    def order(self) -> tuple[int, int]:
        return self.sketch.meeting_order, self.sketch.ordinal


def current_points(
    segments: Sequence[AgendaSegment], inputs: MeetingInputDto, policy: MeetingLinksPolicy
) -> tuple[AgendaPoint, ...]:
    by_ref = {p.reference: p for p in inputs.current_items}
    points = []
    for ordinal, segment in enumerate(segments, start=1):
        members = tuple(by_ref[r] for r in segment.proposals if r in by_ref)
        if not members:
            continue
        sketch = replace(
            _sketch(segment.title or "", members, policy),
            meeting_order=len(inputs.prior_notes) + 1,
            ordinal=ordinal,
        )
        points.append(AgendaPoint(inputs.note_id, segment.agenda_id, segment.ref, sketch))
    return tuple(points)


def prior_points(
    notes: Sequence[PriorNoteDto], policy: MeetingLinksPolicy
) -> tuple[AgendaPoint, ...]:
    points = []
    ordered = sorted(notes, key=lambda note: (note.started_at, note.note_id))
    for meeting, note in enumerate(ordered, start=1):
        by_id = {p.reference.id: p for p in note.proposals}
        for ordinal, agenda in enumerate(note.agendas, start=1):
            members = tuple(by_id[i] for i in agenda.proposal_ids if i in by_id)
            sketch = replace(
                _sketch(agenda.title, members, policy),
                meeting_order=meeting,
                ordinal=ordinal,
                started_at=note.started_at,
            )
            previous = (
                (agenda.previous.note_id, agenda.previous.agenda_id, None)
                if agenda.previous
                else None
            )
            points.append(AgendaPoint(note.note_id, agenda.id, None, sketch, previous))
    return tuple(points)


def _sketch(
    title: str, members: Sequence[MeetingProposalDto | PriorProposalDto], policy: MeetingLinksPolicy
) -> AgendaSketchDto:
    return AgendaSketchDto(
        title=title,
        lines=tuple(f"({p.kind.value}) {p.content}" for p in members)[: policy.agenda_members],
        conclusions=tuple(p.content for p in members if p.kind in CONCLUSION_KINDS)[
            : policy.agenda_members
        ],
        open_items=tuple(
            p.content
            for p in members
            if p.kind in (ProposalKind.QUESTION, ProposalKind.ISSUE)
            and p.status is ProposalStatus.OPEN
        )[: policy.agenda_members],
    )


def known_parents(points: Sequence[AgendaPoint]) -> dict[AgendaKey, AgendaKey]:
    by_key = {point.key: point for point in points}
    return {
        point.key: point.previous
        for point in points
        if point.previous in by_key
        and point.previous is not None
        and by_key[point.previous].order < point.order
    }
