"""앞선 명제를 글자·의미·최근성 순위로 합칩니다."""

import math
import re
from collections.abc import Mapping, Sequence
from operator import mul

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationTargetDto
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.rank_fusion import fused_score, ranks_of
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["CandidateRanker", "accepts_relation_pair", "rank_prior_candidates"]


class CandidateRanker:
    """후보 묶음 하나에 대해 명제를 여럿 줄 세웁니다.

    후보의 trigram 과 정규화 벡터는 처음 견줄 때 한 번만 셉니다. 명제 하나를 후보 수백과 견주므로 쌍마다
    다시 세면 회의 하나에 이벤트 루프가 1초 가까이 멈춥니다. 견줄 명제가 없으면 세지 않고, 회의 하나를
    처리하는 동안만 들고 있습니다. 크기는 이미 메모리에 있는 후보 본문 · 벡터에 비례합니다.
    """

    def __init__(
        self,
        pool: Sequence[RelationTargetDto],
        vectors: Mapping[str, tuple[float, ...]],
        policy: MeetingLinksPolicy,
    ) -> None:
        self._pool = pool
        self._vectors = vectors
        self._policy = policy
        self._grams: dict[int, frozenset[str]] = {}
        self._units: dict[int, tuple[float, ...] | None] = {}

    def rank(self, proposal: MeetingProposalDto) -> tuple[RelationTargetDto, ...]:
        pool, policy = self._pool, self._policy
        surface, semantic = self._scores(proposal)
        kept = {
            i
            for i in surface
            if surface[i] >= policy.trigram_threshold
            or semantic.get(i, -math.inf) >= policy.semantic_threshold
        }
        recency = {
            i: started.timestamp() for i in kept if (started := pool[i].started_at) is not None
        }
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

    def _scores(self, proposal: MeetingProposalDto) -> tuple[dict[int, float], dict[int, float]]:
        query = _trigrams(proposal.content)
        query_unit = _unit(self._vectors.get(proposal.content))
        surface, semantic = {}, {}
        for i, target in enumerate(self._pool):
            if not accepts_relation_pair(proposal.kind, target.kind):
                continue
            grams = self._grams.get(i)
            if grams is None:
                grams = self._grams[i] = _trigrams(target.content)
            union = query | grams
            surface[i] = len(query & grams) / len(union) if union else 0.0
            if i not in self._units:
                self._units[i] = _unit(self._vectors.get(target.content))
            similarity = _cosine(query_unit, self._units[i])
            if similarity is not None:
                semantic[i] = similarity
        return surface, semantic


def rank_prior_candidates(
    proposal: MeetingProposalDto,
    pool: Sequence[RelationTargetDto],
    vectors: Mapping[str, tuple[float, ...]],
    policy: MeetingLinksPolicy,
) -> tuple[RelationTargetDto, ...]:
    """명제 하나만 줄 세울 때입니다. 여럿이면 `CandidateRanker` 하나를 나눠 씁니다."""
    return CandidateRanker(pool, vectors, policy).rank(proposal)


def accepts_relation_pair(source: ProposalKind, target: ProposalKind) -> bool:
    return any(
        fate.accepts_pair(source, target)
        for fate in LinkFate
        if fate.is_strong() or fate is LinkFate.SUCCEEDS
    )


def _trigrams(text: str) -> frozenset[str]:
    """pg_trgm 과 같은 낱말 경계입니다. 운영 검색과 T4 의 글자 축이 이 규약을 씁니다."""
    return frozenset(
        padded[i : i + 3]
        for word in re.findall(r"\w+", text.lower())
        for padded in (f"  {word} ",)
        for i in range(len(padded) - 2)
    )


def _cosine(left: tuple[float, ...] | None, right: tuple[float, ...] | None) -> float | None:
    if left is None or right is None or len(left) != len(right):
        return None
    similarity: float = sum(map(mul, left, right))
    return similarity


def _unit(vector: tuple[float, ...] | None) -> tuple[float, ...] | None:
    """정규화한 벡터입니다. 없거나 유한하지 않거나 길이가 0 이면 None 입니다."""
    if not vector or not all(math.isfinite(value) for value in vector):
        return None
    norm = math.hypot(*vector)
    return tuple(value / norm for value in vector) if norm else None
