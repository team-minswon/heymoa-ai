"""검색 후보를 정책의 관계·방향으로 제한하고 모델 판정을 간선으로 되돌립니다."""

from collections import Counter
from collections.abc import Mapping, Sequence

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.relations import RelateAnswerDto, RelateCandidateDto, RelateRequestDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationPolicy
from heymoa.domain.value_objects.relations.lifecycle import RelationEdgeVo

__all__ = ["build_relate_request", "to_relation_edges"]


def build_relate_request(
    new: Sequence[SettleProposalDto],
    older: Sequence[SettleProposalDto],
    candidates: Mapping[Tsid, tuple[Tsid, ...]],
    policy: RelationPolicy,
) -> RelateRequestDto:
    by_id = {p.id: p for p in (*older, *new)}
    rows: list[RelateCandidateDto] = []
    seen: set[RelationEdgeVo] = set()
    for item in new:
        for kind, rule in policy.relations.items():
            choices: list[RelateCandidateDto] = []
            for partner_id in candidates.get(item.id, ()):
                partner = by_id.get(partner_id)
                if partner is None or partner.id == item.id:
                    continue
                for source, target in ((item, partner), (partner, item)):
                    if not rule.accepts(source.kind, target.kind):
                        continue
                    edge = RelationEdgeVo(str(source.id), str(target.id), kind)
                    if edge not in seen and len(choices) < policy.max_candidates_per_question:
                        choices.append(RelateCandidateDto(item.id, edge, rule))
                        seen.add(edge)
            rows.extend(choices)
    shown = {p for row in rows for p in (row.edge.source, row.edge.target)}
    proposals = tuple(
        sorted((p for p in by_id.values() if str(p.id) in shown), key=lambda p: p.last_sequence)
    )
    return RelateRequestDto(proposals, tuple(rows), tuple(p.id for p in new))


def to_relation_edges(
    request: RelateRequestDto, answer: RelateAnswerDto
) -> tuple[RelationEdgeVo, ...]:
    """실제로 물은 종류·방향의 판정만 후보 순서와 종류별 선택 상한에 맞춰 간선으로 남깁니다."""
    selected = set(answer.edges)
    counts: Counter[tuple[Tsid, str]] = Counter()
    edges: list[RelationEdgeVo] = []
    for candidate in request.candidates:
        edge = candidate.edge
        key = (candidate.anchor, edge.kind)
        if edge in selected and edge not in edges and counts[key] < candidate.rule.max_targets:
            edges.append(edge)
            counts[key] += 1
    return tuple(edges)
