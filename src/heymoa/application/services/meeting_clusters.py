"""RELATIONS 결과를 주제 클러스터로 묶고 단락의 골격을 채웁니다. 모델 호출은 없습니다.

안건이 뿌리이고 BELONGS_TO 가 1차 소속입니다. 나머지 관계와 원장의 resolves 링크(질문 → 해결 명제)는
방향 없이 이어 붙여(union-find) 안건에 직접 안 붙은 명제도 이웃을 따라 같은 클러스터에 둡니다. 어느
안건에도 닿지 않는 성분은 뿌리 없는 클러스터이고, 관계가 하나도 없는 명제(소속 없는 안건 포함)는
마지막 묶음 하나에 모아 요약이 빠뜨리지 않게 합니다. 같은 입력이면 같은 출력입니다.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.application.dto.meeting_analysis.review import AnalysisReference, ReviewItem
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterMember,
    ClusterSet,
    ClusterSignals,
    MeetingCluster,
    RelationKey,
    SummaryInput,
)
from heymoa.application.services.meeting_relation_graph import RelationGraph
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.meeting_summary import (
    CENTER_KINDS,
    CONCLUSION_KINDS,
    is_unresolved,
    member_rank,
)
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = ["ClusterItems", "build_clusters", "split_cluster"]

_LAST = float("inf")


def build_clusters(inputs: MeetingInput, graph: RelationGraph) -> ClusterSet:
    """그래프 층이 정렬·상한을 끝낸 관계로 클러스터를 만듭니다. 철회 명제는 들어오지 않습니다."""
    items = ClusterItems(inputs)
    relations = [
        r for r in graph.result.relations if r.source in items.nodes and r.target in items.nodes
    ]
    root_of = _assign_roots(items, relations)
    grouped: dict[AnalysisReference | int, list[AnalysisReference]] = defaultdict(list)
    for node, root in root_of.items():
        grouped[root].append(node)
    clusters = sorted(
        (_cluster(items, relations, root, members) for root, members in grouped.items()),
        key=lambda c: (
            c.signals.agenda_sequence or _LAST,
            items.first_sequence(c.members[0].proposal),
        ),
    )
    placed = {c.agenda for c in clusters} | {m.proposal for c in clusters for m in c.members}
    leftover = [n for n in items.nodes if n not in placed]
    if leftover:
        clusters.append(_cluster(items, [], 0, leftover))
    return ClusterSet(tuple(c.numbered(i) for i, c in enumerate(clusters, start=1)))


def split_cluster(
    inputs: SummaryInput,
    cluster: MeetingCluster,
    groups: tuple[tuple[AnalysisReference, ...], ...],
    first_ordinal: int,
) -> tuple[MeetingCluster, ...]:
    """큰 묶음을 주제 그룹으로 나눕니다. 그룹은 코드가 단락의 인용에서 도출한 것이라 구성원을 빠짐없이
    한 번씩 덮으며, 그렇지 않으면 도출이 틀린 것입니다.

    같은 안건이 그룹마다 뿌리로 남고, 그룹을 가로지르는 관계는 빠집니다. 다중 소속은 부모에만 둡니다.

    Raises:
        ValueError: 그룹이 둘 미만이거나 구성원을 정확히 나누지 않을 때.
    """
    flat = [ref for group in groups for ref in group]
    members = {m.proposal for m in cluster.members}
    if len(groups) < 2 or len(set(flat)) != len(flat) or set(flat) != members:
        raise ValueError("나눈 그룹이 묶음의 구성원을 빠짐없이 한 번씩 덮어야 합니다")
    items = ClusterItems(inputs.meeting)
    keys = set(cluster.relations)
    relations = [
        r for r in inputs.relations.relations if RelationKey(r.source, r.target, r.kind) in keys
    ]
    root: AnalysisReference | int = cluster.agenda if cluster.agenda is not None else 0
    return tuple(
        replace(_cluster(items, relations, root, list(group)), also=()).numbered(
            first_ordinal + index
        )
        for index, group in enumerate(groups)
    )


class ClusterItems:
    """철회를 뺀 분석 항목과, 정렬·판정에 쓰는 조회입니다."""

    def __init__(self, inputs: MeetingInput) -> None:
        originals = {item.reference: item for item in inputs.proposals}
        self._items = {
            item.reference: item
            for item in inputs.analysis_items
            if not (
                isinstance(item, MeetingProposal) and item.close_reason is CloseReason.RETRACTED
            )
        }
        self._originals = originals
        self._sequences = {u.id: u.sequence for u in inputs.utterances}

    @property
    def nodes(self) -> tuple[AnalysisReference, ...]:
        return tuple(self._items)

    def kind(self, reference: AnalysisReference) -> ProposalKind:
        return self._items[reference].kind

    def status(self, reference: AnalysisReference) -> ProposalStatus:
        item = self._items[reference]
        if isinstance(item, MeetingProposal):
            return item.status
        # 검토 항목은 상태가 없어 원본의 상태를 따르고, 원본 없는 새 항목은 열린 것으로 봅니다.
        original = self._originals.get(item.original) if item.original is not None else None
        return original.status if original is not None else ProposalStatus.OPEN

    def first_sequence(self, reference: AnalysisReference) -> float:
        item: MeetingProposal | ReviewItem = self._items[reference]
        return min((self._sequences[c.segment_id] for c in item.citations), default=_LAST)

    @property
    def resolved_links(self) -> tuple[tuple[AnalysisReference, AnalysisReference], ...]:
        """원장이 표시한 (질문, 해결 명제) 링크입니다. 양 끝이 다 분석 항목일 때만 엣지입니다."""
        return tuple(
            (item.resolves, item.reference)
            for item in self._items.values()
            if isinstance(item, MeetingProposal)
            and item.resolves is not None
            and item.resolves in self._items
        )

    def agenda_sequence(self, reference: AnalysisReference) -> int | None:
        first = self.first_sequence(reference)
        return None if first == _LAST else int(first)


def _assign_roots(
    items: ClusterItems, relations: list[MeetingRelation]
) -> dict[AnalysisReference, AnalysisReference | int]:
    """구성원마다 뿌리(안건 참조, 뿌리 없는 성분은 번호)를 정합니다. 안건 자신은 구성원이 아닙니다."""
    parent: dict[AnalysisReference, AnalysisReference] = {}

    def find(node: AnalysisReference) -> AnalysisReference:
        while parent.setdefault(node, node) != node:
            node = parent[node]
        return node

    agendas_of: dict[AnalysisReference, list[AnalysisReference]] = defaultdict(list)
    for r in relations:
        if r.kind is MeetingRelationKind.BELONGS_TO:
            agendas_of[r.source].append(r.target)
        else:
            parent[find(r.source)] = find(r.target)
    for question, resolver in items.resolved_links:
        parent[find(question)] = find(resolver)
    own = {
        node: min(agendas, key=lambda a: (items.first_sequence(a), a.id))
        for node, agendas in agendas_of.items()
    }
    components: dict[AnalysisReference, list[AnalysisReference]] = defaultdict(list)
    for node in parent:
        components[find(node)].append(node)
    root_of: dict[AnalysisReference, AnalysisReference | int] = dict(own)
    for number, members in enumerate(components.values(), start=1):
        reached = sorted(
            {own[m] for m in members if m in own}, key=lambda a: (items.first_sequence(a), a.id)
        )
        for member in members:
            root_of.setdefault(member, reached[0] if reached else number)
    return root_of


@dataclass(frozen=True, slots=True)
class _Draft:
    agenda: AnalysisReference | None
    members: tuple[ClusterMember, ...]
    relations: tuple[RelationKey, ...]
    also: tuple[AnalysisReference, ...]
    signals: ClusterSignals
    center: AnalysisReference | None

    def numbered(self, ordinal: int) -> MeetingCluster:
        return MeetingCluster(
            ordinal, self.agenda, self.members, self.relations, self.also, self.signals, self.center
        )


def _cluster(
    items: ClusterItems,
    relations: list[MeetingRelation],
    root: AnalysisReference | int,
    nodes: list[AnalysisReference],
) -> _Draft:
    agenda = None if isinstance(root, int) else root
    inside = set(nodes) | ({agenda} if agenda is not None else set())
    kept = [r for r in relations if r.source in inside and r.target in inside]
    certain = {
        end for r in kept if r.judgment is RelationJudgment.PROPOSED for end in (r.source, r.target)
    }
    ordered = sorted(
        nodes, key=lambda n: (member_rank(items.kind(n)), items.first_sequence(n), n.id)
    )
    # 관계 없는 묶음의 구성원은 어떤 관계로도 안 들어왔으니 불확실 표시가 없습니다.
    members = tuple(
        ClusterMember(n, items.kind(n), bool(kept) and n not in certain) for n in ordered
    )
    # 관계 순서는 모델이 낸 순서가 아니라 구성원 순서를 따릅니다. 같은 입력이면 같은 출력이어야 합니다.
    position = {n: i for i, n in enumerate((agenda, *ordered))}
    kept.sort(key=lambda r: (position[r.source], position[r.target], r.kind.value))
    also = tuple(
        r.source
        for r in relations
        if r.kind is MeetingRelationKind.BELONGS_TO
        and r.target == agenda
        and r.source not in inside
    )
    return _Draft(
        agenda,
        members,
        tuple(RelationKey(r.source, r.target, r.kind) for r in kept),
        also,
        ClusterSignals(
            len(members),
            sum(m.kind in CONCLUSION_KINDS for m in members),
            sum(is_unresolved(m.kind, items.status(m.proposal)) for m in members),
            items.agenda_sequence(agenda) if agenda is not None else None,
        ),
        agenda if agenda is not None else _center(members, kept),
    )


def _center(
    members: tuple[ClusterMember, ...], kept: list[MeetingRelation]
) -> AnalysisReference | None:
    """관계를 가장 많이 맺은 결정·이슈입니다. 동률이면 구성원 순서(종류 → 발화 순)의 앞입니다."""
    degree: Counter[AnalysisReference] = Counter()
    for r in kept:
        degree[r.source] += 1
        degree[r.target] += 1
    candidates = [m.proposal for m in members if m.kind in CENTER_KINDS and degree[m.proposal]]
    return max(candidates, key=lambda ref: degree[ref], default=None)
