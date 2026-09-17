"""모델이 질문마다 고른 후보 번호를 관계로 되돌리고 규칙에 어긋난 것을 걸러냅니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.candidates import RelationQuestion
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import RelationEdge
from heymoa.domain.value_objects.relation_pairs import PairResolution

__all__ = ["AnswerRejection", "RejectionReason", "ResolvedAnswers", "resolve_answers"]


class RejectionReason(StrEnum):
    UNKNOWN_CANDIDATE = "UNKNOWN_CANDIDATE"
    ENDPOINT_KIND = "ENDPOINT_KIND"
    SELF_RELATION = "SELF_RELATION"
    PAIR_PREFER = "PAIR_PREFER"
    PAIR_REVIEW = "PAIR_REVIEW"
    """겹침을 정하지 못해 보류했습니다. 재확인으로 보냅니다."""


@dataclass(frozen=True, slots=True)
class AnswerRejection:
    reason: RejectionReason
    relation: str
    target: str | None


@dataclass(frozen=True, slots=True)
class ResolvedAnswers:
    edges: tuple[RelationEdge, ...]
    rejections: tuple[AnswerRejection, ...]


def resolve_answers(
    source: str,
    source_kind: ProposalKind,
    questions: Sequence[RelationQuestion],
    answers: Mapping[str, Sequence[int]],
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
) -> ResolvedAnswers:
    """질문 칸의 번호를 관계로 바꾸고 끝점·자기 관계·겹침 정책을 적용합니다.

    Args:
        answers: 관계 칸(`RelationRule.field`) → 그 질문 안에서 1부터 매긴 후보 번호입니다.
            답이 없는 칸은 관계 없음으로 봅니다.
    """
    pairs: list[tuple[str, str]] = []
    rejections: list[AnswerRejection] = []
    for question in questions:
        for number in answers.get(question.rule.field, ()):
            if not 1 <= number <= len(question.candidates):
                rejections.append(
                    AnswerRejection(RejectionReason.UNKNOWN_CANDIDATE, question.relation, None)
                )
                continue
            target = question.candidates[number - 1]
            reason = _invalid(source, source_kind, question.relation, target, kinds, policy)
            if reason is not None:
                rejections.append(AnswerRejection(reason, question.relation, target))
                continue
            pairs.append((question.relation, target))
    edges, held = _apply_pair_policies(source, dict.fromkeys(pairs), kinds, policy)
    return ResolvedAnswers(edges, (*rejections, *held))


def _invalid(
    source: str,
    source_kind: ProposalKind,
    relation: str,
    target: str,
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
) -> RejectionReason | None:
    if target == source:
        return RejectionReason.SELF_RELATION
    if not policy.accepts(relation, source_kind, kinds[target]):
        return RejectionReason.ENDPOINT_KIND
    return None


def _apply_pair_policies(
    source: str,
    pairs: Mapping[tuple[str, str], None],
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
) -> tuple[tuple[RelationEdge, ...], tuple[AnswerRejection, ...]]:
    by_target: dict[str, list[str]] = {}
    for relation, target in pairs:
        by_target.setdefault(target, []).append(relation)
    edges: list[RelationEdge] = []
    rejections: list[AnswerRejection] = []
    for target, relations in by_target.items():
        if len(relations) == 1:
            edges.append(RelationEdge(source, target, relations[0]))
            continue
        decision = policy.pair_policy_for(frozenset(relations), kinds[target])
        kept, reason = _resolve_overlap(relations, decision.resolution, decision.keep)
        edges += [RelationEdge(source, target, relation) for relation in kept]
        rejections += [
            AnswerRejection(reason, relation, target)
            for relation in relations
            if relation not in kept
        ]
    return tuple(edges), tuple(rejections)


def _resolve_overlap(
    relations: list[str], resolution: PairResolution, keep: str | None
) -> tuple[list[str], RejectionReason]:
    if resolution is PairResolution.COEXIST:
        return relations, RejectionReason.PAIR_PREFER
    if resolution is PairResolution.PREFER:
        return [relation for relation in relations if relation == keep], RejectionReason.PAIR_PREFER
    return [], RejectionReason.PAIR_REVIEW
