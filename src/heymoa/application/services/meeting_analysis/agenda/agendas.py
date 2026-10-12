"""확정한 안건으로 명제를 안건과 해석 처리 단위로 나눕니다. 모델 호출은 없습니다.

안건은 회의 뒤 확정(`settle_after_meeting`)이 정한 소속으로 묶고, 안건 안의 명제는 첫 인용 발화 순으로
늘어놓습니다. 소속은 연속 구간이 아니어도 되고 어느 안건에도 속하지 않는 명제는 안건에 놓지 않습니다.
상한을 넘는 안건은 나누지 않고 해석 호출의 처리 단위로만 고르게 나눕니다. 확정이 실패하면 개수로 자른
연속 구간으로 물러섭니다. 같은 입력이면 같은 출력입니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.agenda import AgendaDraftDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy

__all__ = [
    "AgendaSegment",
    "AgendaUnit",
    "Agendas",
    "ProposalTimeline",
    "build_agendas",
    "build_settled_agendas",
]

_Boundary = tuple[int, str | None]
"""안건이 시작하는 0 기반 자리와 제목입니다."""


type _Moment = tuple[float, float, Tsid]
"""명제 하나를 마지막·처음 인용 발화 sequence 와 id 로 견주는 열쇠입니다."""

_UNCITED = float("inf")


@dataclass(frozen=True, slots=True)
class ProposalTimeline:
    """철회를 뺀 명제가 회의에서 처음·마지막으로 다뤄진 발화입니다. 인용 발화가 없는 명제는 맨 뒤입니다.

    안건 경계는 처음 다룬 순서(`ordered`)로 자르고, "뒤에 정한 것이 최종" 을 묻는 결정 종합·조각 결론 대조는
    마지막으로 다룬 순서(`last_key`)로 번호를 매깁니다. 초반에 나와 끝에 다시 확정한 결정이 중간의 대안보다
    뒤에 서게 하려는 것입니다.
    """

    ordered: tuple[MeetingProposalDto, ...]
    """처음 다룬 순서입니다. 같으면 id 순입니다. 경계 번호가 이 순서를 가리킵니다."""
    spans: Mapping[ProposalReferenceDto, tuple[float, float]]
    """명제마다 (처음, 마지막) 인용 발화 sequence 입니다."""

    @classmethod
    def of(cls, inputs: MeetingInputDto) -> "ProposalTimeline":
        sequences = {u.id: u.sequence for u in inputs.utterances}
        spans: dict[ProposalReferenceDto, tuple[float, float]] = {}
        for proposal in inputs.current_items:
            cited = [sequences[c.segment_id] for c in proposal.citations]
            spans[proposal.reference] = (min(cited), max(cited)) if cited else (_UNCITED, _UNCITED)
        ordered = sorted(
            inputs.current_items, key=lambda p: (spans[p.reference][0], p.reference.id)
        )
        return cls(tuple(ordered), spans)

    def last_key(self, references: Iterable[ProposalReferenceDto]) -> _Moment:
        """참조 가운데 가장 늦게 다룬 명제의 열쇠입니다. 마지막·처음 인용 발화, id 순으로 견줍니다."""
        return max((self.spans[r][1], self.spans[r][0], r.id) for r in references)


# 아래 세 타입은 `build_agendas` 의 결과 모양이라 함께 둡니다.
@dataclass(frozen=True, slots=True)
class AgendaSegment:
    """안건 하나와 그 소속 명제입니다. 명제는 첫 인용 발화 순입니다."""

    title: str | None
    """확정이 정한 제목입니다. 확정 대신 개수로 잘랐으면 None 입니다."""
    agenda_id: Tsid | None
    """이어 쓰는 안건의 id 입니다. 새 안건과 개수로 자른 구간은 None 입니다."""
    ref: str | None
    """새 안건의 요청 안 임시 참조입니다."""
    completed: bool
    proposals: tuple[ProposalReferenceDto, ...]
    """비어 있을 수 있습니다 — 사람이 회의 전에 적었고 회의에서 다루지 않은 안건입니다."""


@dataclass(frozen=True, slots=True)
class AgendaUnit:
    """해석 호출 하나에 싣는 명제입니다. 안건 하나 안의 발화 순 연속 조각입니다."""

    agenda: int
    """이 조각이 속한 안건의 1 기반 순번입니다."""
    proposals: tuple[ProposalReferenceDto, ...]


@dataclass(frozen=True, slots=True)
class Agendas:
    segments: tuple[AgendaSegment, ...]
    units: tuple[AgendaUnit, ...]
    proposals: Mapping[ProposalReferenceDto, MeetingProposalDto]
    """안건에 놓인 명제입니다. 해석 입력과 대체 결과가 참조로 본문을 찾습니다."""
    timeline: ProposalTimeline


def build_agendas(
    timeline: ProposalTimeline,
    drafts: tuple[AgendaDraftDto, ...] | None,
    policy: AgendaSummaryPolicy,
) -> Agendas:
    """경계로 안건을 만들고 안건마다 처리 단위로 나눕니다.

    Args:
        drafts: 모델이 준 경계입니다. None 이면 모델 경계가 실패한 것이라 상한마다 개수로 자릅니다.

    Raises:
        ValueError: 경계가 비었거나 명제 범위 밖을 가리킬 때.
    """
    ordered = timeline.ordered
    count = len(ordered)
    cap = policy.max_unit_proposals
    segments = _model_segments(drafts, count) if drafts is not None else _count_segments(count, cap)
    segments = _merge_short(segments, count, policy.min_agenda_proposals)
    bounds = [start for start, _ in segments] + [count]
    built: list[AgendaSegment] = []
    units: list[AgendaUnit] = []
    for ordinal, ((start, title), end) in enumerate(zip(segments, bounds[1:], strict=True), 1):
        proposals = ordered[start:end]
        refs = tuple(p.reference for p in proposals)
        built.append(AgendaSegment(title, None, None, False, refs))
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


def _model_segments(drafts: tuple[AgendaDraftDto, ...], count: int) -> list[_Boundary]:
    """경계를 자리 순으로 정렬합니다. 같은 자리는 처음 것을 쓰고, 첫 안건은 첫 명제부터 덮습니다."""
    if not drafts or any(not 1 <= d.start <= count for d in drafts):
        raise ValueError("안건 경계가 비었거나 명제 범위 밖을 가리킵니다")
    first: dict[int, str | None] = {}
    for draft in sorted(drafts, key=lambda d: d.start):
        first.setdefault(draft.start - 1, draft.title.strip() or None)
    segments = sorted(first.items())
    segments[0] = (0, segments[0][1])
    return segments


def _count_segments(count: int, cap: int) -> list[_Boundary]:
    return [(start, None) for start in range(0, count, cap)]


def _merge_short(segments: list[_Boundary], count: int, minimum: int) -> list[_Boundary]:
    """명제가 `minimum` 개보다 적은 안건을 앞 안건에 붙입니다. 첫 안건이 짧으면 다음 안건을 붙입니다."""
    merged = list(segments)
    index = 0
    while len(merged) > 1 and index < len(merged):
        end = merged[index + 1][0] if index + 1 < len(merged) else count
        if end - merged[index][0] >= minimum:
            index += 1
            continue
        drop = index if index > 0 else 1
        del merged[drop]
        index = max(0, drop - 1)
    return merged


def _split_evenly(
    refs: tuple[ProposalReferenceDto, ...], cap: int
) -> tuple[tuple[ProposalReferenceDto, ...], ...]:
    """상한을 넘으면 같은 크기로 고르게 나눕니다. 14 개는 12 + 2 가 아니라 7 + 7 입니다."""
    pieces = -(-len(refs) // cap)
    size = -(-len(refs) // pieces)
    return tuple(refs[i : i + size] for i in range(0, len(refs), size))
