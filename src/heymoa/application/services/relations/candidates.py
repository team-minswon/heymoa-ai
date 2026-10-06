"""새 명제가 관계를 맺을 후보와, 출발 종류별로 묻는 질문을 만듭니다.

같은 분석 묶음과 같은 안건 구간은 유사도에 기대지 않고 전부 후보로 넣고, 그 밖의 범위만
검색 결과에서 가져옵니다. 관계가 몰리는 가까운 범위를 빠뜨리지 않기 위해서입니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.relations import RelationQuestionDto
from heymoa.application.policies.relations import RelationPolicy, RelationRule
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["CandidateScope", "build_questions", "compose_candidates", "count_cut_candidates"]


@dataclass(frozen=True, slots=True)
class CandidateScope:
    cycle_group: Sequence[str]
    """같은 분석 묶음에서 함께 확정된 명제입니다."""
    agenda_segment: Sequence[str]
    """같은 안건 구간의 명제입니다. 분할이 없으면 비웁니다."""
    retrieved: Sequence[str]
    """그 밖의 범위에서 검색이 순위대로 고른 명제입니다."""


def compose_candidates(
    source: str,
    source_kind: ProposalKind,
    scope: CandidateScope,
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
    *,
    linked: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """가까운 범위 전부와 검색 상위를 합쳐, 출발 종류가 가리킬 수 있는 명제만 남깁니다.

    가까운 범위가 전체 상한을 넘으면 가까운 범위를 자르고 검색 몫은 남깁니다. 검색이 다른
    안건·승인 기억을 보는 유일한 통로라서입니다.

    Args:
        linked: 출발 명제와 열린 관계로 이미 이어진 명제입니다. 같은 쌍에 관계를 하나만 두려고 뺍니다.
    """
    allowed = policy.targets_of(source_kind)

    def eligible(items: Sequence[str]) -> list[str]:
        return [
            item
            for item in items
            if item != source and item not in linked and kinds[item] in allowed
        ]

    near = list(dict.fromkeys((*eligible(scope.cycle_group), *eligible(scope.agenda_segment))))
    retrieved = [item for item in eligible(scope.retrieved) if item not in near][
        : min(policy.retrieval_candidates, policy.max_candidates)
    ]
    return (*near[: policy.max_candidates - len(retrieved)], *retrieved)


def build_questions(
    source_kind: ProposalKind,
    candidates: Sequence[str],
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
) -> tuple[RelationQuestionDto, ...]:
    """출발 종류가 가질 수 있는 관계마다 도착 종류가 맞는 후보만 묶습니다.

    Returns:
        물을 것이 없으면 빈 튜플입니다. 출발할 관계가 없거나, `skip_when_no_candidates`가
        켜져 있고 모든 질문의 후보가 비었을 때입니다. 이때 모델을 부르지 않습니다.
    """
    questions = tuple(
        RelationQuestionDto(
            relation,
            rule,
            _accepted(rule, source_kind, candidates, kinds)[: policy.max_candidates_per_question],
        )
        for relation, rule in policy.for_source(source_kind)
    )
    if policy.skip_when_no_candidates and not any(question.candidates for question in questions):
        return ()
    return questions


def count_cut_candidates(
    source_kind: ProposalKind,
    candidates: Sequence[str],
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
) -> int:
    """질문 하나의 후보 상한(`max_candidates_per_question`)에 잘려 묻지 못한 관계 × 후보 수입니다."""
    return sum(
        max(
            0,
            len(_accepted(rule, source_kind, candidates, kinds))
            - policy.max_candidates_per_question,
        )
        for _, rule in policy.for_source(source_kind)
    )


def _accepted(
    rule: RelationRule,
    source_kind: ProposalKind,
    candidates: Sequence[str],
    kinds: Mapping[str, ProposalKind],
) -> tuple[str, ...]:
    return tuple(item for item in candidates if rule.accepts(source_kind, kinds[item]))
