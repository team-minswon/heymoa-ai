"""회의 중 관계 호출의 입력을 만들고, 답을 「결정의 이유」 간선으로 되돌립니다.

간선은 코드가 정합니다. 모델은 새 명제마다 후보 하나와 그 쪽(유리·불리·무관)만 고르고, 유리이고 후보 안이며
종류 규칙에 맞을 때만 이유 → 결정 방향으로 남깁니다. 어긋난 칸은 그 칸만 버립니다.
"""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.relations import RelateAnswerDto, RelateRequestDto, Stance
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.agendas import RelationCandidatePolicy

__all__ = ["build_relate_request", "to_reason_edges"]

type ReasonEdge = tuple[Tsid, Tsid]
"""(이유 명제 id, 결정 명제 id)."""


def build_relate_request(
    new: Sequence[SettleProposalDto],
    older: Sequence[SettleProposalDto],
    candidates: Mapping[Tsid, tuple[Tsid, ...]],
) -> RelateRequestDto:
    """후보가 있는 새 명제와 그 후보만 근거 순서로 싣습니다."""
    shown = set(candidates) | {c for cs in candidates.values() for c in cs}
    proposals = tuple(
        sorted((p for p in (*older, *new) if p.id in shown), key=lambda p: p.last_sequence)
    )
    return RelateRequestDto(
        proposals=proposals,
        new=tuple(p.id for p in new if p.id in candidates),
        candidates=dict(candidates),
    )


def to_reason_edges(
    request: RelateRequestDto, answer: RelateAnswerDto, policy: RelationCandidatePolicy
) -> tuple[ReasonEdge, ...]:
    kinds = {p.id: p.kind for p in request.proposals}
    edges: list[ReasonEdge] = []
    for cell in answer.cells:
        partner = cell.partner
        if partner is None or cell.stance is not Stance.FOR:
            continue
        if partner not in request.candidates.get(cell.new, ()):
            continue
        edge = _oriented(cell.new, partner, kinds, policy)
        if edge is not None and edge not in edges:
            edges.append(edge)
    return tuple(edges)


def _oriented(
    a: Tsid, b: Tsid, kinds: Mapping[Tsid, object], policy: RelationCandidatePolicy
) -> ReasonEdge | None:
    if kinds.get(a) in policy.sources and kinds.get(b) in policy.targets:
        return (a, b)
    if kinds.get(b) in policy.sources and kinds.get(a) in policy.targets:
        return (b, a)
    return None
