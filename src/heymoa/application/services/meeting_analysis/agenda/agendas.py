"""모델이 준 안건 경계로 명제를 안건과 해석 처리 단위로 나눕니다. 모델 호출은 없습니다.

명제를 첫 인용 발화 순으로 늘어놓고 경계마다 안건 하나(`MeetingClusterDto`)를 만듭니다. 하한보다 짧은
안건은 앞 안건에 붙입니다. 상한을 넘는 안건은 나누지 않고 해석 호출의 처리 단위로만 고르게 나눕니다.
관계와 안건 소속(BELONGS_TO)은 경계에 쓰지 않습니다. 같은 입력이면 같은 출력입니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.agenda import AgendaDraftDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelationDto
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterMemberDto,
    ClusterSetDto,
    ClusterSignalsDto,
    MeetingClusterDto,
    RelationKeyDto,
)
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_analysis.agenda.clusters import ClusterItems
from heymoa.domain.value_objects.meeting_summary import (
    CONCLUSION_KINDS,
    is_unresolved,
    member_rank,
)
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["AgendaUnit", "Agendas", "build_agendas", "order_proposals"]

_Segment = tuple[int, str | None]
"""안건이 시작하는 0 기반 자리와 제목입니다."""


# 아래 두 타입은 `build_agendas` 의 결과 모양이라 함께 둡니다.
@dataclass(frozen=True, slots=True)
class AgendaUnit:
    """해석 호출 하나에 싣는 명제입니다. 안건 하나 안의 발화 순 연속 조각입니다."""

    agenda: int
    """이 조각이 속한 안건(클러스터)의 순번입니다."""
    proposals: tuple[ProposalReferenceDto, ...]


@dataclass(frozen=True, slots=True)
class Agendas:
    clustering: ClusterSetDto
    titles: tuple[str | None, ...]
    """안건마다 모델이 준 제목입니다. 경계를 개수로 대신했으면 None 입니다."""
    units: tuple[AgendaUnit, ...]

    def __post_init__(self) -> None:
        if len(self.titles) != len(self.clustering.clusters):
            raise ValueError("안건 제목은 안건마다 하나여야 합니다")


def order_proposals(inputs: MeetingInputDto) -> tuple[MeetingProposalDto, ...]:
    """철회를 뺀 명제를 첫 인용 발화 순으로 늘어놓습니다. 경계 번호가 이 순서를 가리킵니다."""
    items = ClusterItems(inputs)
    return tuple(
        sorted(
            inputs.current_items,
            key=lambda p: (items.first_sequence(p.reference), p.reference.id),
        )
    )


def build_agendas(
    inputs: MeetingInputDto,
    drafts: tuple[AgendaDraftDto, ...] | None,
    policy: AgendaSummaryPolicy,
    relations: Sequence[MeetingRelationDto],
) -> Agendas:
    """경계로 안건을 만들고 안건마다 처리 단위로 나눕니다.

    Args:
        drafts: 모델이 준 경계입니다. None 이면 모델 경계가 실패한 것이라 상한마다 개수로 자릅니다.
        relations: 안건에 실을 관계입니다. 두 끝이 한 안건 안에 있는 것만 실립니다.
            관계 해석을 끄면 비웁니다.

    Raises:
        ValueError: 경계가 비었거나 명제 범위 밖을 가리킬 때.
    """
    ordered = order_proposals(inputs)
    count = len(ordered)
    cap = policy.max_unit_proposals
    segments = _model_segments(drafts, count) if drafts is not None else _count_segments(count, cap)
    segments = _merge_short(segments, count, policy.min_agenda_proposals)
    items = ClusterItems(inputs)
    bounds = [start for start, _ in segments] + [count]
    clusters: list[MeetingClusterDto] = []
    units: list[AgendaUnit] = []
    for ordinal, (start, end) in enumerate(zip(bounds, bounds[1:], strict=False), start=1):
        proposals = ordered[start:end]
        clusters.append(_cluster(items, ordinal, proposals, relations))
        refs = tuple(p.reference for p in proposals)
        units.extend(AgendaUnit(ordinal, piece) for piece in _split_evenly(refs, cap))
    return Agendas(ClusterSetDto(tuple(clusters)), tuple(t for _, t in segments), tuple(units))


def _model_segments(drafts: tuple[AgendaDraftDto, ...], count: int) -> list[_Segment]:
    """경계를 자리 순으로 정렬합니다. 같은 자리는 처음 것을 쓰고, 첫 안건은 첫 명제부터 덮습니다."""
    if not drafts or any(not 1 <= d.start <= count for d in drafts):
        raise ValueError("안건 경계가 비었거나 명제 범위 밖을 가리킵니다")
    first: dict[int, str | None] = {}
    for draft in sorted(drafts, key=lambda d: d.start):
        first.setdefault(draft.start - 1, draft.title.strip() or None)
    segments = sorted(first.items())
    segments[0] = (0, segments[0][1])
    return segments


def _count_segments(count: int, cap: int) -> list[_Segment]:
    return [(start, None) for start in range(0, count, cap)]


def _merge_short(segments: list[_Segment], count: int, minimum: int) -> list[_Segment]:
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


def _cluster(
    items: ClusterItems,
    ordinal: int,
    proposals: tuple[MeetingProposalDto, ...],
    relations: Sequence[MeetingRelationDto],
) -> MeetingClusterDto:
    """안건 하나입니다. 경계로 들어온 구성원이라 불확실 표시가 없습니다."""
    agenda = _agenda_root(proposals)
    nodes = sorted(
        (p.reference for p in proposals if p.reference != agenda),
        key=lambda n: (member_rank(items.kind(n)), items.first_sequence(n), n.id),
    )
    members = tuple(ClusterMemberDto(n, items.kind(n), False) for n in nodes)
    position = {n: i for i, n in enumerate((agenda, *nodes))}
    kept = sorted(
        (r for r in relations if r.source in position and r.target in position),
        key=lambda r: (position[r.source], position[r.target], r.kind.value),
    )
    return MeetingClusterDto(
        ordinal,
        agenda,
        members,
        tuple(dict.fromkeys(RelationKeyDto(r.source, r.target, r.kind) for r in kept)),
        (),
        ClusterSignalsDto(
            len(members),
            sum(m.kind in CONCLUSION_KINDS for m in members),
            sum(is_unresolved(m.kind, items.status(m.proposal)) for m in members),
            items.agenda_sequence(agenda) if agenda is not None else None,
        ),
        agenda,
    )


def _agenda_root(proposals: tuple[MeetingProposalDto, ...]) -> ProposalReferenceDto | None:
    """안건 안에 실시간 lane 의 AGENDA 명제가 있으면 처음 것이 뿌리입니다. 구성원이 남을 때만입니다."""
    if len(proposals) < 2:
        return None
    return next((p.reference for p in proposals if p.kind is ProposalKind.AGENDA), None)
