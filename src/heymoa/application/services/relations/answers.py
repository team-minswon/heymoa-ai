"""모델이 질문마다 고른 후보 번호를 관계로 되돌리고 규칙에 어긋난 것을 걸러냅니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.relations import RelationQuestionDto
from heymoa.application.policies.relations import RelationPolicy
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import RelationEdgeVo
from heymoa.domain.value_objects.relation_pairs import PairResolution

__all__ = ["AnswerRejection", "RejectionReason", "ResolvedAnswers", "resolve_answers"]


class RejectionReason(StrEnum):
    UNKNOWN_CANDIDATE = "UNKNOWN_CANDIDATE"
    ENDPOINT_KIND = "ENDPOINT_KIND"
    SELF_RELATION = "SELF_RELATION"
    PAIR_PREFER = "PAIR_PREFER"
    PAIR_REVIEW = "PAIR_REVIEW"
    """겹침을 정하지 못해 보류했습니다. 재확인으로 보냅니다."""
    ALREADY_LINKED = "ALREADY_LINKED"
    """도착이 이미 반대 방향의 열린 관계로 이어져 있습니다. 같은 쌍에 관계는 하나입니다."""


@dataclass(frozen=True, slots=True)
class AnswerRejection:
    reason: RejectionReason
    relation: str
    target: str | None


@dataclass(frozen=True, slots=True)
class ResolvedAnswers:
    edges: tuple[RelationEdgeVo, ...]
    rejections: tuple[AnswerRejection, ...]
    recheck: tuple[RelationEdgeVo, ...] = ()
    """새 답과 겹쳐 겹침 정책이 남기지 않은 기존 열린 관계입니다. 재확인으로 보냅니다."""


def resolve_answers(
    source: str,
    source_kind: ProposalKind,
    questions: Sequence[RelationQuestionDto],
    answers: Mapping[str, Sequence[int]],
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
    existing: Mapping[str, frozenset[str]] | None = None,
) -> ResolvedAnswers:
    """질문의 번호를 관계로 바꾸고 끝점·자기 관계·겹침 정책을 적용합니다.

    Args:
        answers: 관계 종류 → 그 질문 안에서 1부터 매긴 후보 번호입니다.
            답이 없는 관계는 관계 없음으로 봅니다.
        existing: 도착 명제 → 이 출발 명제에서 이미 열려 있는 관계 종류입니다. 겹침 정책은
            새 답과 기존 관계를 합쳐 판단합니다.
    """
    pairs: list[tuple[str, str]] = []
    rejections: list[AnswerRejection] = []
    for question in questions:
        for number in answers.get(question.relation, ()):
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
    resolved = _apply_pair_policies(source, pairs, kinds, policy, existing or {})
    return ResolvedAnswers(resolved.edges, (*rejections, *resolved.rejections), resolved.recheck)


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
    pairs: Sequence[tuple[str, str]],
    kinds: Mapping[str, ProposalKind],
    policy: RelationPolicy,
    existing: Mapping[str, frozenset[str]],
) -> ResolvedAnswers:
    by_target: dict[str, list[str]] = {}
    for relation, target in dict.fromkeys(pairs):
        by_target.setdefault(target, []).append(relation)
    edges: list[RelationEdgeVo] = []
    rejections: list[AnswerRejection] = []
    recheck: list[RelationEdgeVo] = []
    for target, new in by_target.items():
        old = sorted(existing.get(target, frozenset()) - set(new))
        relations = [*new, *old]
        if len(relations) == 1:
            edges.append(RelationEdgeVo(source, target, new[0]))
            continue
        decision = policy.pair_policy_for(frozenset(relations), kinds[target])
        kept, reason = _resolve_overlap(relations, decision.resolution, decision.keep)
        edges += [RelationEdgeVo(source, target, kind) for kind in new if kind in kept]
        rejections += [AnswerRejection(reason, kind, target) for kind in new if kind not in kept]
        recheck += [RelationEdgeVo(source, target, kind) for kind in old if kind not in kept]
    return ResolvedAnswers(tuple(edges), tuple(rejections), tuple(recheck))


def _resolve_overlap(
    relations: list[str], resolution: PairResolution, keep: str | None
) -> tuple[list[str], RejectionReason]:
    if resolution is PairResolution.COEXIST:
        return relations, RejectionReason.PAIR_PREFER
    if resolution is PairResolution.PREFER:
        return [relation for relation in relations if relation == keep], RejectionReason.PAIR_PREFER
    return [], RejectionReason.PAIR_REVIEW
