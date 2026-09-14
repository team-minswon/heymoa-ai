"""선별을 지난 관계를 그래프로 보고 정렬·cycle 제거·상한 필터를 합니다. 모델 호출은 없습니다.

우선순위는 점수가 아니라 정렬 키입니다 — 근거 겹침(관계의 인용 발화가 양 끝 명제의 인용과 겹치는
수) → 판단(PROPOSED 앞) → 발화 순. 가중치를 만들지 않아 값이 두 벌 될 일이 없습니다.

cycle 은 어휘가 못 만들게 설계하는 대신 여기서 내립니다. 순위 순으로 하나씩 넣다가 cycle 을 닫는
관계는 사유와 함께 내리므로, 어휘를 넓힐 때 구조를 다시 증명하지 않아도 되고 관계 하나 때문에
영역이 죽지 않습니다. 이슈↔결정 왕복(BACKGROUND 와 RESOLVES)만은 "배경이 된 이슈를 그 결정이
해결한다" 라 의미상 정상이라 검사에서 빼고 표시만 합니다. 차수 상한은 정책이고, 넘치면 순위 낮은
것부터 내려 사유로 남깁니다.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.result import MeetingRelation, RelationResult
from heymoa.application.dto.meeting_analysis.review import AnalysisReference, ReviewItem
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import RelationGraphPolicy
from heymoa.application.services.meeting_references import DroppedRelation
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["RelationGraph", "build_relation_graph"]

_ROUND_TRIP = frozenset({MeetingRelationKind.BACKGROUND, MeetingRelationKind.RESOLVES})
"""이슈↔결정 왕복을 이루는 두 종류입니다. 이 둘은 cycle 검사에서 뺍니다."""


@dataclass(frozen=True, slots=True)
class RelationGraph:
    result: RelationResult
    """우선순위로 정렬된 관계입니다. cycle 이나 상한으로 내린 것은 빠져 있습니다."""
    round_trips: tuple[tuple[AnalysisReference, AnalysisReference], ...]
    """서로를 배경·해결로 가리키는 (이슈, 결정) 쌍입니다. 정상이라 표시만 합니다."""
    orphan_agendas: tuple[AnalysisReference, ...]
    """아무 명제도 소속되지 않은 안건입니다. 요약이 "논의 없음" 으로 알 수 있게 남깁니다."""
    dropped: tuple[DroppedRelation, ...]
    """cycle 이나 차수 상한으로 내린 관계와 사유입니다."""


def build_relation_graph(
    inputs: MeetingInput, result: RelationResult, policy: RelationGraphPolicy | None
) -> RelationGraph:
    """관계를 정렬하고 cycle 을 내린 뒤 상한을 적용합니다. `policy` 가 없으면 상한은 두지 않습니다."""
    proposals: dict[AnalysisReference, MeetingProposal | ReviewItem] = {
        item.reference: item for item in inputs.analysis_items
    }
    sequences = {item.id: item.sequence for item in inputs.utterances}

    def key(relation: MeetingRelation) -> tuple[int, int, int]:
        endpoints = {
            citation.segment_id
            for item in (proposals[relation.source], proposals[relation.target])
            for citation in item.citations
        }
        overlap = sum(1 for citation in relation.citations if citation in endpoints)
        first = min((sequences.get(c, 0) for c in relation.citations), default=len(sequences) + 1)
        return (-overlap, 0 if relation.judgment is RelationJudgment.PROPOSED else 1, first)

    ranked = sorted(result.relations, key=key)
    acyclic, cycled = _break_cycles(ranked)
    kept, capped = _cap_degrees(acyclic, policy)
    return RelationGraph(
        replace(result, relations=tuple(kept)),
        _round_trips(kept),
        _orphan_agendas(proposals, kept),
        tuple(cycled + capped),
    )


def _break_cycles(
    ranked: list[MeetingRelation],
) -> tuple[list[MeetingRelation], list[DroppedRelation]]:
    """순위 순으로 넣다가 cycle 을 닫는 관계를 내립니다. 왕복 종류는 검사하지 않습니다."""
    edges: dict[Tsid, set[Tsid]] = {}
    kept: list[MeetingRelation] = []
    dropped: list[DroppedRelation] = []
    for relation in ranked:
        source, target = relation.source.id, relation.target.id
        if relation.kind not in _ROUND_TRIP and _reaches(edges, target, source):
            dropped.append(
                DroppedRelation(relation.kind, "먼저 채택한 관계와 cycle 을 이루어 내렸습니다")
            )
            continue
        kept.append(relation)
        if relation.kind not in _ROUND_TRIP:
            edges.setdefault(source, set()).add(target)
    return kept, dropped


def _reaches(edges: dict[Tsid, set[Tsid]], start: Tsid, goal: Tsid) -> bool:
    seen: set[Tsid] = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if node == goal:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(edges.get(node, ()))
    return False


def _cap_degrees(
    ranked: list[MeetingRelation], policy: RelationGraphPolicy | None
) -> tuple[list[MeetingRelation], list[DroppedRelation]]:
    if policy is None:
        return ranked, []
    # 상한은 (종류, 세는 끝) 입니다. 출발이 여럿을 가리키는 종류는 출발 기준, 하나가 여럿을 받는
    # 종류(해결·설명)는 도착 기준입니다.
    limits = {
        MeetingRelationKind.REPORTS_PROGRESS: ("출발", policy.max_progress_targets),
        MeetingRelationKind.SUPPORTS_DECISION: ("출발", policy.max_supported_decisions),
        MeetingRelationKind.BELONGS_TO: ("출발", policy.max_agenda_memberships),
        MeetingRelationKind.RESOLVES: ("도착", policy.max_resolvers),
        MeetingRelationKind.EXPLAINS: ("도착", policy.max_explanations),
    }
    seen: Counter[tuple[MeetingRelationKind, AnalysisReference]] = Counter()
    kept: list[MeetingRelation] = []
    capped: list[DroppedRelation] = []
    for relation in ranked:
        limit = limits.get(relation.kind)
        if limit is None:
            kept.append(relation)
            continue
        side, count = limit
        slot = (relation.kind, relation.source if side == "출발" else relation.target)
        seen[slot] += 1
        if seen[slot] <= count:
            kept.append(relation)
        else:
            capped.append(
                DroppedRelation(
                    relation.kind, f"{side} 명제 하나의 차수 상한 {count} 을 넘었습니다"
                )
            )
    return kept, capped


def _round_trips(
    relations: Iterable[MeetingRelation],
) -> tuple[tuple[AnalysisReference, AnalysisReference], ...]:
    background = {
        (r.source, r.target) for r in relations if r.kind is MeetingRelationKind.BACKGROUND
    }
    return tuple(
        (r.target, r.source)
        for r in relations
        if r.kind is MeetingRelationKind.RESOLVES and (r.target, r.source) in background
    )


def _orphan_agendas(
    proposals: dict[AnalysisReference, MeetingProposal | ReviewItem],
    relations: Iterable[MeetingRelation],
) -> tuple[AnalysisReference, ...]:
    members = {r.target for r in relations if r.kind is MeetingRelationKind.BELONGS_TO}
    return tuple(
        reference
        for reference, item in proposals.items()
        if item.kind is ProposalKind.AGENDA and reference not in members
    )
