"""앞선 명제를 글자·의미·최근성 순위로 합칩니다."""

import math
import re
from collections.abc import Mapping, Sequence

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationTargetDto
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.rank_fusion import fused_score, ranks_of
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["accepts_relation_pair", "rank_prior_candidates"]


def rank_prior_candidates(
    proposal: MeetingProposalDto,
    pool: Sequence[RelationTargetDto],
    vectors: Mapping[str, tuple[float, ...]],
    policy: MeetingLinksPolicy,
) -> tuple[RelationTargetDto, ...]:
    surface, semantic = _scores(proposal, pool, vectors)
    kept = {
        i
        for i in surface
        if surface[i] >= policy.trigram_threshold
        or semantic.get(i, -math.inf) >= policy.semantic_threshold
    }
    recency = {i: started.timestamp() for i in kept if (started := pool[i].started_at) is not None}
    recent = sorted(
        kept, key=lambda i: (recency.get(i, -math.inf), str(pool[i].reference.id)), reverse=True
    )
    order = {i: n for n, i in enumerate(recent)}
    ranks = [
        ranks_of({i: surface[i] for i in kept}, order),
        ranks_of({i: score for i, score in semantic.items() if i in kept}, order),
        ranks_of(recency, order),
    ]
    ranked = sorted(kept, key=lambda i: (-fused_score(ranks, i), order[i]))
    return tuple(pool[i] for i in ranked[: policy.candidates_per_proposal])


def _scores(
    proposal: MeetingProposalDto,
    pool: Sequence[RelationTargetDto],
    vectors: Mapping[str, tuple[float, ...]],
) -> tuple[dict[int, float], dict[int, float]]:
    query = _trigrams(proposal.content)
    surface, semantic = {}, {}
    for i, target in enumerate(pool):
        if not accepts_relation_pair(proposal.kind, target.kind):
            continue
        grams = _trigrams(target.content)
        union = query | grams
        surface[i] = len(query & grams) / len(union) if union else 0.0
        similarity = _cosine(vectors.get(proposal.content), vectors.get(target.content))
        if similarity is not None:
            semantic[i] = similarity
    return surface, semantic


def accepts_relation_pair(source: ProposalKind, target: ProposalKind) -> bool:
    return any(
        fate.accepts_pair(source, target)
        for fate in LinkFate
        if fate.is_strong() or fate is LinkFate.SUCCEEDS
    )


def _trigrams(text: str) -> frozenset[str]:
    # pg_trgm과 같은 낱말 경계를 사용합니다. 운영 검색과 T4의 글자 축이 이 규약을 씁니다.
    return frozenset(
        padded[i : i + 3]
        for word in re.findall(r"\w+", text.lower())
        for padded in (f"  {word} ",)
        for i in range(len(padded) - 2)
    )


def _cosine(left: tuple[float, ...] | None, right: tuple[float, ...] | None) -> float | None:
    if not left or not right or len(left) != len(right):
        return None
    if not all(math.isfinite(value) for value in (*left, *right)):
        return None
    left_norm, right_norm = math.hypot(*left), math.hypot(*right)
    if not left_norm or not right_norm:
        return None
    return sum(a / left_norm * (b / right_norm) for a, b in zip(left, right, strict=True))
