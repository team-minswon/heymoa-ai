"""선별을 지난 관계를 그래프로 보고 검증·정렬·상한 필터를 합니다. 모델 호출은 없습니다.

관계 어휘는 종류 사이로만 흐르고(결정 → 할 일, 이슈 → 결정, 결정 → 이슈, 이슈 → 할 일, 여섯 종류 →
안건, 현황 → 결정·할 일·이슈, 인사이트 → 결정) 안건은 들어오기만 하므로, cycle 이 생길 수 있는
자리는 이슈↔결정(BACKGROUND 와 RESOLVES)뿐입니다. 그 왕복은 "배경이 된 이슈를 그 결정이 해결한다"
라 의미상 정상이고 표시만 합니다. 그 밖의 cycle 은 구조상 성립할 수 없습니다.

우선순위는 점수가 아니라 정렬 키입니다 — 근거 겹침(관계의 인용 발화가 양 끝 명제의 인용과 겹치는
수) → 판단(PROPOSED 앞) → 발화 순. 가중치를 만들지 않아 값이 두 벌 될 일이 없습니다. 차수 상한은
정책이고, 넘치면 순위 낮은 것부터 내려 사유로 남깁니다.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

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
"""이슈↔결정 왕복을 이루는 두 종류입니다. 이 둘 밖에서 cycle 이 보이면 어휘 정의가 바뀐 것입니다."""


@dataclass(frozen=True, slots=True)
class RelationGraph:
    result: RelationResult
    """우선순위로 정렬된 관계입니다. 상한에 걸린 것은 빠져 있습니다."""
    round_trips: tuple[tuple[AnalysisReference, AnalysisReference], ...]
    """서로를 배경·해결로 가리키는 (이슈, 결정) 쌍입니다. 정상이라 표시만 합니다."""
    orphan_agendas: tuple[AnalysisReference, ...]
    """아무 명제도 소속되지 않은 안건입니다. 요약이 "논의 없음" 으로 알 수 있게 남깁니다."""
    capped: tuple[DroppedRelation, ...]
    """차수 상한에 걸려 내린 관계와 사유입니다."""


def build_relation_graph(
    inputs: MeetingInput, result: RelationResult, policy: RelationGraphPolicy | None
) -> RelationGraph:
    """관계를 정렬하고 상한을 적용합니다. `policy` 가 없으면 검증·정렬만 합니다.

    Raises:
        ValueError: 이슈↔결정 밖에서 cycle 이 보일 때. 출력 구조나 어휘 정의가 어긋난 것입니다.
    """
    proposals: dict[AnalysisReference, MeetingProposal | ReviewItem] = {
        item.reference: item for item in inputs.analysis_items
    }
    sequences = {item.id: item.sequence for item in inputs.utterances}
    _require_only_round_trips(result.relations)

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
    kept, capped = _cap_degrees(ranked, policy)
    return RelationGraph(
        RelationResult(result.contexts, tuple(kept)),
        _round_trips(kept),
        _orphan_agendas(proposals, kept),
        tuple(capped),
    )


def _require_only_round_trips(relations: Iterable[MeetingRelation]) -> None:
    """이슈↔결정 왕복 종류를 뺀 그래프는 반드시 비순환입니다. 종류 흐름이 그렇게 정의돼 있습니다."""
    edges: dict[Tsid, set[Tsid]] = {}
    for relation in relations:
        if relation.kind not in _ROUND_TRIP:
            edges.setdefault(relation.source.id, set()).add(relation.target.id)
    state: dict[Tsid, int] = {}

    def visit(node: Tsid) -> None:
        state[node] = 1
        for nxt in edges.get(node, ()):
            if state.get(nxt) == 1:
                raise ValueError(
                    "이슈·결정 왕복 밖에서 cycle 이 생겼습니다 — 관계 어휘 정의를 확인하세요"
                )
            if nxt not in state:
                visit(nxt)
        state[node] = 2

    for node in list(edges):
        if node not in state:
            visit(node)


def _cap_degrees(
    ranked: list[MeetingRelation], policy: RelationGraphPolicy | None
) -> tuple[list[MeetingRelation], list[DroppedRelation]]:
    if policy is None:
        return ranked, []
    limits = {
        MeetingRelationKind.REPORTS_PROGRESS: policy.max_progress_targets,
        MeetingRelationKind.SUPPORTS_DECISION: policy.max_supported_decisions,
        MeetingRelationKind.BELONGS_TO: policy.max_agenda_memberships,
    }
    seen: Counter[tuple[MeetingRelationKind, AnalysisReference]] = Counter()
    kept: list[MeetingRelation] = []
    capped: list[DroppedRelation] = []
    for relation in ranked:
        limit = limits.get(relation.kind)
        if limit is None:
            kept.append(relation)
            continue
        slot = (relation.kind, relation.source)
        seen[slot] += 1
        if seen[slot] <= limit:
            kept.append(relation)
        else:
            capped.append(
                DroppedRelation(relation.kind, f"출발 명제 하나의 차수 상한 {limit} 을 넘었습니다")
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
