"""다듬기 호출의 초안을 관계로 되돌리고 한 나무로 모읍니다. 모델 호출은 없습니다.

나무의 규칙 셋을 여기서 지킵니다 — 명제마다 부모는 하나, 같은 쌍에는 관계 하나, 부모 관계에 cycle 없음.
먼저 들어온 것이 이깁니다. 순서는 사람이 승인한 관계 → 덩어리 다듬기 → 혼자인 명제 잇기 → 대표끼리 잇기이고,
호출 안에서는 모델이 낸 순서입니다. 곁가지(반박)는 부모 자리를 쓰지 않고 `relations.yml` 의 출발당 상한만 받습니다.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.refinement import (
    InheritedRelationsDto,
    LinkDraftDto,
    LinkDraftsDto,
    LinkInputDto,
    LinkOutcomeDto,
    LinkPurpose,
    RefinedRelationsDto,
    RefinementReportDto,
    RelationClusterDto,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelationDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.meeting_analysis.references import resolve_citations
from heymoa.application.services.meeting_analysis.relations.refinement import build_relation
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment

__all__ = ["assemble_relations", "to_relations"]


def to_relations(
    call: LinkInputDto, drafts: LinkDraftsDto, policy: RelationPolicy
) -> tuple[tuple[MeetingRelationDto, ...], int]:
    """호출 하나의 초안을 관계로 되돌립니다. 규칙에 안 맞는 판정은 그것만 버리고 수를 셉니다.

    자식이 아닌 번호가 자식 칸에, 부모 후보가 아닌 번호가 부모 칸에 오거나, 종류·끝점이 정의에 맞지 않거나,
    근거 번호가 입력에 없으면 버립니다. 부모가 None 이거나 판단 보류인 판정은 "부모 없음" 이라 세지 않습니다.
    """
    numbered = dict(enumerate(call.proposals, start=1))
    parents, lost_parents = _parent_relations(call, numbered, drafts, policy)
    challenges, lost_challenges = _challenge_relations(call, numbered, drafts, policy)
    return (*parents, *challenges), drafts.rejected + lost_parents + lost_challenges


def _parent_relations(
    call: LinkInputDto,
    numbered: Mapping[int, MeetingProposalDto],
    drafts: LinkDraftsDto,
    policy: RelationPolicy,
) -> tuple[list[MeetingRelationDto], int]:
    children, parents = set(call.children), set(call.parents)
    kept: list[MeetingRelationDto] = []
    dropped = 0
    for link in drafts.links:
        # 부모가 확실하지 않은 명제는 접지 않고 최상위 바로 아래에 둡니다(부모 없음).
        if link.parent is None or link.judgment is RelationJudgment.UNCERTAIN:
            continue
        child, parent = numbered.get(link.child), numbered.get(link.parent)
        try:
            if child is None or parent is None or link.kind is None:
                raise ValueError("입력에 없는 번호이거나 종류가 비었습니다")
            kind = MeetingRelationKind(link.kind)
            if child.reference not in children or parent.reference not in parents:
                raise ValueError("자식·부모 자리가 아닌 명제입니다")
            if not kind.is_parent() or not policy.accepts(kind.value, child.kind, parent.kind):
                raise ValueError("정의가 허용하지 않는 부모 관계입니다")
            kept.append(_relation(call, policy, child.reference, parent.reference, kind, link))
        except ValueError:
            dropped += 1
    return kept, dropped


def _challenge_relations(
    call: LinkInputDto,
    numbered: Mapping[int, MeetingProposalDto],
    drafts: LinkDraftsDto,
    policy: RelationPolicy,
) -> tuple[list[MeetingRelationDto], int]:
    kind = MeetingRelationKind.CHALLENGES
    kept: list[MeetingRelationDto] = []
    dropped = 0
    for challenge in drafts.challenges:
        source, target = numbered.get(challenge.source), numbered.get(challenge.target)
        try:
            if source is None or target is None:
                raise ValueError("입력에 없는 번호입니다")
            if not policy.accepts(kind.value, source.kind, target.kind):
                raise ValueError("정의가 허용하지 않는 반박입니다")
            kept.append(
                build_relation(
                    policy,
                    source.reference,
                    target.reference,
                    kind,
                    RelationJudgment.PROPOSED,
                    challenge.reason,
                    resolve_citations(call.meeting, challenge.citations),
                )
            )
        except ValueError:
            dropped += 1
    return kept, dropped


def _relation(
    call: LinkInputDto,
    policy: RelationPolicy,
    child: ProposalReferenceDto,
    parent: ProposalReferenceDto,
    kind: MeetingRelationKind,
    link: LinkDraftDto,
) -> MeetingRelationDto:
    return build_relation(
        policy,
        child,
        parent,
        kind,
        link.judgment,
        link.reason,
        resolve_citations(call.meeting, link.citations),
    )


def assemble_relations(
    inherited: InheritedRelationsDto,
    clusters: Sequence[RelationClusterDto],
    calls: Sequence[LinkInputDto],
    outcomes: Sequence[LinkOutcomeDto],
    policy: RelationPolicy,
    *,
    ledger_failed: bool = False,
) -> RefinedRelationsDto:
    """호출 결과를 한 나무로 모읍니다. 실패한 덩어리 다듬기는 그 덩어리의 초안을 그대로 씁니다.

    덩어리 다듬기 결과에서 언급되지 않은 자식은 초안의 부모를 그대로 둡니다. 모델이 부모를 비우면 끊은 것입니다.
    """
    refined = {c for call in calls if call.purpose is LinkPurpose.REFINE for c in call.children}
    # 다듬지 않은 큰 덩어리의 초안은 그대로 둡니다.
    proposed: list[MeetingRelationDto] = [
        *inherited.approved,
        *(r for c in clusters if not set(c.members) <= refined for r in c.drafts),
    ]
    dropped = 0
    for call, outcome in zip(calls, outcomes, strict=True):
        if outcome.drafts is None:
            if call.purpose is LinkPurpose.REFINE:
                proposed += call.drafts
            continue
        relations, lost = to_relations(call, outcome.drafts, policy)
        dropped += lost
        proposed += relations
        if call.purpose is LinkPurpose.REFINE:
            decided = _decided_children(call, outcome.drafts, relations)
            proposed += [r for r in call.drafts if r.source not in decided]
    kept = _tree(proposed, inherited.rejected, policy)
    report = _report(inherited.drafts, kept, clusters, calls, outcomes, dropped)
    return RefinedRelationsDto(kept, replace(report, ledger_failed=ledger_failed))


def _decided_children(
    call: LinkInputDto, drafts: LinkDraftsDto, accepted: Sequence[MeetingRelationDto]
) -> set[ProposalReferenceDto]:
    """초안을 대신하는 판정을 받은 자식입니다. 검사를 지난 부모와, 부모를 비우거나 보류한 판정만 셉니다.

    검사에서 버려진 판정(정의 밖 종류·표 밖 번호)은 대신하지 못해 그 자식은 초안의 부모를 그대로 둡니다.
    """
    numbered = dict(enumerate(call.proposals, start=1))
    children = set(call.children)
    emptied = {
        numbered[link.child].reference
        for link in drafts.links
        if link.child in numbered
        and (link.parent is None or link.judgment is RelationJudgment.UNCERTAIN)
    }
    parented = {r.source for r in accepted if r.kind.is_parent()}
    return (emptied | parented) & children


def _tree(
    proposed: Iterable[MeetingRelationDto],
    rejected: frozenset[frozenset[ProposalReferenceDto]],
    policy: RelationPolicy,
) -> tuple[MeetingRelationDto, ...]:
    """부모 하나·쌍 하나·cycle 없음·곁가지 상한을 먼저 온 순서로 지킵니다."""
    parent_of: dict[Tsid, Tsid] = {}
    pairs: set[frozenset[Tsid]] = {frozenset(ref.id for ref in pair) for pair in rejected}
    challenges: Counter[Tsid] = Counter()
    limit = policy.rule(MeetingRelationKind.CHALLENGES.value).max_targets
    kept: list[MeetingRelationDto] = []
    for relation in proposed:
        source, target = relation.source.id, relation.target.id
        pair = frozenset({source, target})
        if pair in pairs:
            continue
        if relation.kind.is_parent():
            if source in parent_of or _reaches(parent_of, target, source):
                continue
            parent_of[source] = target
        else:
            if challenges[source] >= limit:
                continue
            challenges[source] += 1
        pairs.add(pair)
        kept.append(relation)
    return tuple(kept)


def _reaches(parent_of: dict[Tsid, Tsid], start: Tsid, goal: Tsid) -> bool:
    """`start` 에서 부모를 따라 올라가 `goal` 에 닿는지입니다. 닿으면 새 관계가 cycle 을 닫습니다."""
    node: Tsid | None = start
    seen: set[Tsid] = set()
    while node is not None and node not in seen:
        if node == goal:
            return True
        seen.add(node)
        node = parent_of.get(node)
    return False


def _report(
    drafts: Sequence[MeetingRelationDto],
    kept: Sequence[MeetingRelationDto],
    clusters: Sequence[RelationClusterDto],
    calls: Sequence[LinkInputDto],
    outcomes: Sequence[LinkOutcomeDto],
    dropped: int,
) -> RefinementReportDto:
    final = {(r.source.id, r.target.id): r.kind for r in kept}
    final_pairs = {frozenset(pair) for pair in final}
    had_parent = {r.source.id for r in drafts if r.kind.is_parent()}
    inherited = sum(1 for r in drafts if final.get((r.source.id, r.target.id)) is r.kind)
    changed = sum(
        1
        for r in drafts
        if frozenset({r.source.id, r.target.id}) in final_pairs
        and final.get((r.source.id, r.target.id)) is not r.kind
    )
    return RefinementReportDto(
        inherited=inherited,
        cut=len(drafts) - inherited - changed,
        changed=changed,
        filled=sum(1 for r in kept if r.kind.is_parent() and r.source.id not in had_parent),
        cluster_sizes=tuple(len(c.members) for c in clusters if len(c.members) > 1),
        calls=len(calls),
        failures=tuple(o.failure for o in outcomes if o.failure is not None),
        dropped=dropped,
    )
