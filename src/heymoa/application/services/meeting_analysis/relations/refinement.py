"""회의 뒤 관계 다듬기의 앞 단계입니다. 원장 초안을 이어받고 덩어리를 묶어 호출 입력을 만듭니다. 모델 호출은 없습니다.

부모 관계만으로 덩어리를 묶습니다. 곁가지(반박)는 대상을 받치지 않아 묶음에 쓰지 않습니다. 혼자인
결정·현안·안건은 자기 자신이 대표인 한 명짜리 덩어리로 봅니다 — 초안이 없을 때도 혼자인 명제가 이어
붙을 자리가 있어야 나무가 섭니다. 같은 입력이면 같은 출력입니다.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from itertools import zip_longest

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.refinement import (
    InheritedRelationsDto,
    LinkInputDto,
    LinkPurpose,
    RelationClusterDto,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelationDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import RelationRefinementPolicy
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.meeting_analysis.agenda.clusters import ClusterItems
from heymoa.application.services.relations.candidates import CandidateScope, compose_candidates
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationStateVo,
    RelationStatus,
)

__all__ = [
    "build_link_inputs",
    "build_relation",
    "inherit_relations",
    "plan_clusters",
]

_ANCHOR_KINDS = (ProposalKind.DECISION, ProposalKind.ISSUE, ProposalKind.QUESTION)
"""대표가 되는 종류의 순서입니다. 안건은 덩어리 밖의 묶음이라 대표 순서에 넣지 않습니다."""

_ALONE_ROOTS = frozenset(
    {ProposalKind.AGENDA, ProposalKind.DECISION, ProposalKind.ISSUE, ProposalKind.QUESTION}
)
"""혼자여도 한 명짜리 덩어리로 서는 종류입니다. 나머지 혼자인 명제는 이들 가운데 부모를 고릅니다.
질문이 들어 있어야 답(ADDRESSES)과 원인 설명(EXPLAINS)이 질문 아래 매달릴 자리가 생깁니다."""

_INHERITED = "실시간 판정을 이어받은 관계입니다."
_APPROVED = "사람이 승인한 관계입니다."


def build_relation(
    policy: RelationPolicy,
    source: ProposalReferenceDto,
    target: ProposalReferenceDto,
    kind: MeetingRelationKind,
    judgment: RelationJudgment,
    reason: str,
    citations: tuple[Tsid, ...],
) -> MeetingRelationDto:
    """정책의 이름과 버전을 실은 관계입니다.

    Raises:
        ValueError: 관계 값의 불변식을 어길 때.
    """
    rule = policy.rule(kind.value)
    return MeetingRelationDto(
        source, target, kind, judgment, reason, citations, rule.label, rule.version
    )


def inherit_relations(
    states: Mapping[RelationEdgeVo, RelationStateVo],
    inputs: MeetingInputDto,
    policy: RelationPolicy,
) -> InheritedRelationsDto:
    """원장의 현재 관계를 이번 job 의 명제 판으로 옮깁니다.

    읽을 상태가 아니거나 재확인 표시가 있거나, 끝점이 이번 명제에 없거나, 종류·끝점이 정의에 맞지 않는
    관계는 버립니다. 원장은 근거 발화를 갖지 않아 초안은 판단 보류로 둡니다. 사람이 승인한 관계는 두 끝점의
    인용을 근거로 싣습니다.
    """
    items = {str(item.reference.id): item for item in inputs.current_items}
    drafts: list[MeetingRelationDto] = []
    approved: list[MeetingRelationDto] = []
    rejected: set[frozenset[ProposalReferenceDto]] = set()
    for edge, state in states.items():
        source, target = items.get(edge.source), items.get(edge.target)
        if source is None or target is None or edge.kind not in MeetingRelationKind:
            continue
        if not policy.accepts(edge.kind, source.kind, target.kind):
            continue
        kind = MeetingRelationKind(edge.kind)
        if state.human_decided and state.status is RelationStatus.REJECTED:
            rejected.add(frozenset({source.reference, target.reference}))
            continue
        if state.needs_recheck or state.status not in policy.readable_statuses:
            continue
        if state.human_decided:
            approved.append(
                build_relation(
                    policy,
                    source.reference,
                    target.reference,
                    kind,
                    RelationJudgment.PROPOSED,
                    _APPROVED,
                    _endpoint_citations(source, target),
                )
            )
            continue
        drafts.append(
            build_relation(
                policy,
                source.reference,
                target.reference,
                kind,
                RelationJudgment.UNCERTAIN,
                _INHERITED,
                (),
            )
        )
    return InheritedRelationsDto(tuple(drafts), tuple(approved), frozenset(rejected))


def _endpoint_citations(*items: MeetingProposalDto) -> tuple[Tsid, ...]:
    return tuple(dict.fromkeys(c.segment_id for item in items for c in item.citations))


def plan_clusters(
    inputs: MeetingInputDto, relations: Sequence[MeetingRelationDto]
) -> tuple[tuple[RelationClusterDto, ...], tuple[ProposalReferenceDto, ...]]:
    """부모 관계로 덩어리를 묶습니다.

    Returns:
        발화 순 덩어리(한 명짜리 결정·현안·안건 포함)와, 어느 덩어리에도 없는 혼자인 명제입니다.
    """
    items = ClusterItems(inputs)
    parent: dict[ProposalReferenceDto, ProposalReferenceDto] = {node: node for node in items.nodes}

    def find(node: ProposalReferenceDto) -> ProposalReferenceDto:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    inside = [r for r in relations if r.source in parent and r.target in parent]
    for relation in inside:
        if relation.kind.is_parent():
            parent[find(relation.source)] = find(relation.target)
    groups: dict[ProposalReferenceDto, list[ProposalReferenceDto]] = defaultdict(list)
    for node in items.nodes:
        groups[find(node)].append(node)

    def order(node: ProposalReferenceDto) -> tuple[float, str]:
        return items.first_sequence(node), str(node.id)

    clusters: list[RelationClusterDto] = []
    alone: list[ProposalReferenceDto] = []
    for members in groups.values():
        if len(members) == 1 and items.kind(members[0]) not in _ALONE_ROOTS:
            alone.append(members[0])
            continue
        ordered = tuple(sorted(members, key=order))
        member_set = set(ordered)
        drafts = tuple(r for r in inside if r.source in member_set and r.target in member_set)
        clusters.append(
            RelationClusterDto(ordered, _representative(items, ordered, drafts), drafts)
        )
    clusters.sort(key=lambda c: order(c.members[0]))
    return tuple(clusters), tuple(sorted(alone, key=order))


def _representative(
    items: ClusterItems,
    members: tuple[ProposalReferenceDto, ...],
    drafts: tuple[MeetingRelationDto, ...],
) -> ProposalReferenceDto:
    """부모가 없는 결정을 먼저, 다음은 아무 결정, 현안 순으로 고르고 없으면 가장 이른 명제입니다."""
    children = {r.source for r in drafts if r.kind.is_parent()}
    for kind in _ANCHOR_KINDS:
        found = [m for m in members if items.kind(m) is kind]
        top = [m for m in found if m not in children]
        if top or found:
            return (top or found)[0]
    return members[0]


def build_link_inputs(
    inputs: MeetingInputDto,
    clusters: Sequence[RelationClusterDto],
    alone: Sequence[ProposalReferenceDto],
    relations: RelationPolicy,
    limits: RelationRefinementPolicy,
    retrieved: Mapping[ProposalReferenceDto, Sequence[ProposalReferenceDto]],
) -> tuple[LinkInputDto, ...]:
    """덩어리 다듬기·혼자인 명제 잇기·대표끼리 잇기의 호출 입력입니다. 서로 기다리지 않습니다.

    Args:
        retrieved: 혼자인 명제마다 검색이 순위대로 고른 대표입니다. 색인이 없으면 비웁니다.
    """
    by_reference = {item.reference: item for item in inputs.current_items}
    items = ClusterItems(inputs)

    def proposals(references: Sequence[ProposalReferenceDto]) -> tuple[MeetingProposalDto, ...]:
        return tuple(by_reference[r] for r in references)

    calls = [
        LinkInputDto(
            inputs, LinkPurpose.REFINE, proposals(c.members), c.members, c.members, c.drafts
        )
        for c in clusters
        if 1 < len(c.members) <= limits.max_cluster_proposals
    ]
    representatives = tuple(c.representative for c in clusters)
    calls += _attach_inputs(inputs, items, alone, representatives, relations, limits, retrieved)
    calls += _connect_inputs(inputs, items, representatives, limits)
    return tuple(calls)


def _alternate(near: list[str], searched: list[str]) -> list[str]:
    """가까운 후보와 검색 후보를 번갈아 늘어놓습니다. 상한에 잘려도 두 몫이 함께 남습니다."""
    merged: list[str] = []
    for pair in zip_longest(near, searched):
        merged += [item for item in pair if item is not None]
    return merged


def _round_robin(
    per_child: list[list[ProposalReferenceDto]], limit: int
) -> list[ProposalReferenceDto]:
    """자식마다 앞 후보부터 한 개씩 돌아가며 고릅니다. 앞쪽 자식이 상한을 다 쓰지 않게 합니다."""
    chosen: dict[ProposalReferenceDto, None] = {}
    for rank in zip_longest(*per_child):
        for candidate in rank:
            if candidate is not None and len(chosen) < limit:
                chosen.setdefault(candidate, None)
    return list(chosen)


def _connect_inputs(
    inputs: MeetingInputDto,
    items: ClusterItems,
    representatives: tuple[ProposalReferenceDto, ...],
    limits: RelationRefinementPolicy,
) -> list[LinkInputDto]:
    """대표를 발화 순 창으로 나눠 잇습니다. 창마다 가까운 안건을 더하되 호출 하나는 상한을 넘지 않습니다.

    안건 몫은 상한의 절반까지입니다. 안건이 그보다 많으면 창 가운데와 발화가 가까운 안건만 싣습니다.
    """
    by_reference = {item.reference: item for item in inputs.current_items}
    connectable = [r for r in representatives if items.kind(r) is not ProposalKind.AGENDA]
    agendas = [r for r in representatives if items.kind(r) is ProposalKind.AGENDA]
    size = limits.max_connect_proposals
    agenda_slots = min(len(agendas), size // 2)
    step = max(1, size - agenda_slots)
    calls: list[LinkInputDto] = []
    for start in range(0, len(connectable), step):
        window = tuple(connectable[start : start + step])
        middle = items.first_sequence(window[len(window) // 2])
        near = sorted(agendas, key=lambda a: abs(items.first_sequence(a) - middle))
        shown = tuple(
            sorted({*window, *near[:agenda_slots]}, key=lambda r: items.first_sequence(r))
        )
        if len(window) > 1 or agenda_slots:
            calls.append(
                LinkInputDto(
                    inputs,
                    LinkPurpose.CONNECT,
                    tuple(by_reference[r] for r in shown),
                    window,
                    shown,
                )
            )
    return calls


def _attach_inputs(
    inputs: MeetingInputDto,
    items: ClusterItems,
    alone: Sequence[ProposalReferenceDto],
    representatives: tuple[ProposalReferenceDto, ...],
    relations: RelationPolicy,
    limits: RelationRefinementPolicy,
    retrieved: Mapping[ProposalReferenceDto, Sequence[ProposalReferenceDto]],
) -> list[LinkInputDto]:
    """혼자인 명제를 발화 순으로 묶고, 묶음마다 명제별 후보의 합을 부모 후보로 싣습니다.

    후보는 실시간 관계와 같은 `compose_candidates` 가 줄입니다. 가까운 범위는 발화 거리 순 대표입니다.
    """
    by_reference = {item.reference: item for item in inputs.current_items}
    kinds = {str(r.id): items.kind(r) for r in items.nodes}
    reference_of = {str(r.id): r for r in representatives}
    calls: list[LinkInputDto] = []
    for start in range(0, len(alone), limits.attach_batch_size):
        batch = alone[start : start + limits.attach_batch_size]
        per_child: list[list[ProposalReferenceDto]] = []
        children: list[ProposalReferenceDto] = []
        for child in batch:
            here = items.first_sequence(child)
            allowed = relations.targets_of(items.kind(child))
            near = sorted(
                (r for r in representatives if r != child and items.kind(r) in allowed),
                key=lambda r: abs(items.first_sequence(r) - here),
            )
            # 가까운 몫을 검색 몫만큼 비워 둡니다. 다 넣으면 compose_candidates 가 검색 몫을 빼 버립니다.
            room = relations.max_candidates - min(
                relations.retrieval_candidates, relations.max_candidates
            )
            scope = CandidateScope(
                tuple(str(r.id) for r in near[:room]),
                (),
                tuple(str(r.id) for r in retrieved.get(child, ())),
            )
            found = compose_candidates(str(child.id), items.kind(child), scope, kinds, relations)
            if found:
                children.append(child)
                searched = set(scope.retrieved)
                per_child.append(
                    [
                        reference_of[f]
                        for f in _alternate(
                            [f for f in found if f not in searched],
                            [f for f in found if f in searched],
                        )
                        if f in reference_of
                    ]
                )
        chosen = sorted(
            _round_robin(per_child, limits.max_attach_parents),
            key=lambda r: items.first_sequence(r),
        )
        if children and chosen:
            shown = sorted({*children, *chosen}, key=lambda r: items.first_sequence(r))
            calls.append(
                LinkInputDto(
                    inputs,
                    LinkPurpose.ATTACH,
                    tuple(by_reference[r] for r in shown),
                    tuple(children),
                    tuple(chosen),
                )
            )
    return calls
