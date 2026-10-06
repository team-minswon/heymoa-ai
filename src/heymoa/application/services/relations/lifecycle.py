"""관계 이력에 새 사건을 만드는 규칙입니다. 계산만 하고 저장하지 않습니다.

부르는 쪽이 지금까지의 이력을 접은 상태를 넘기면, 이 모듈은 덧붙일 사건만 돌려줍니다.
어느 끝점 변화에 어떤 반응인지는 `RelationPolicy.reactions`가 정합니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from heymoa.application.policies.relations import RelationPolicy
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    EndpointChange,
    Reaction,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationOriginVo,
    RelationStateVo,
    fold_relation_events,
)

__all__ = [
    "ObservedChange",
    "RelationContext",
    "decide_relation",
    "propose_relation",
    "react_to_change",
    "rejected_evidence",
    "rejudge_relation",
    "withdraw_relation",
]


@dataclass(frozen=True, slots=True)
class RelationContext:
    """사건을 만들 때 읽는 현재 모습입니다. 명제의 종류와 판은 변화가 반영된 뒤의 값입니다."""

    states: Mapping[RelationEdgeVo, RelationStateVo]
    kinds: Mapping[str, ProposalKind]
    revisions: Mapping[str, int]
    """명제 → 현재 판입니다. 사건에 걸리는 명제는 전부 들어 있어야 합니다."""
    rejected_evidence: frozenset[tuple[RelationEdgeVo, str]] = frozenset()
    """사람이 기각한 관계와 그때의 근거입니다. 같은 근거로는 다시 제안하지 않습니다."""

    def with_events(self, events: Sequence[RelationEventVo]) -> "RelationContext":
        """우리가 만든 AI 사건을 이어 접은 모습입니다. 이력 전체를 다시 접지 않습니다.

        AI 사건에는 사람의 기각이 없으므로 기각 근거는 그대로 둡니다.
        """
        if not events:
            return self
        return replace(self, states=fold_relation_events(events, self.states))

    def event(
        self,
        type_: RelationEventType,
        edge: RelationEdgeVo,
        *,
        reason: str = "",
        keep: bool = True,
        origin: RelationEdgeVo | None = None,
    ) -> RelationEventVo:
        actor = Actor.USER if type_.is_human_decision() else Actor.AI
        return RelationEventVo(
            type_,
            edge,
            actor,
            self.revisions[edge.source],
            self.revisions[edge.target],
            reason,
            keep,
            None
            if origin is None
            else RelationOriginVo(
                origin, self.revisions[origin.source], self.revisions[origin.target]
            ),
        )


@dataclass(frozen=True, slots=True)
class ObservedChange:
    proposition: str
    change: EndpointChange
    into: str | None = None
    """병합에서 남는 명제입니다."""


def propose_relation(
    context: RelationContext, edge: RelationEdgeVo, evidence: str, policy: RelationPolicy
) -> tuple[RelationEventVo, ...]:
    """새 관계를 제안합니다. 기각된 근거면 아무것도 내지 않습니다.

    Raises:
        ValueError: 정책의 끝점 표가 이 관계를 허용하지 않을 때입니다.
    """
    if (edge, evidence) in context.rejected_evidence:
        return ()
    source, target = context.kinds[edge.source], context.kinds[edge.target]
    if not policy.accepts(edge.kind, source, target):
        raise ValueError(f"끝점 표가 허용하지 않는 관계입니다: {edge}")
    current = context.states.get(edge)
    if current is not None and not current.status.is_closed():
        return ()
    events = [context.event(RelationEventType.ASSERTED, edge, reason=evidence)]
    if edge.kind in policy.supersession_kinds and target is ProposalKind.DECISION:
        events += [
            context.event(RelationEventType.FLAGGED, other, reason="SUPERSESSION")
            for other in _open_touching(context, edge.target)
            if other != edge
        ]
    return tuple(events)


def react_to_change(
    context: RelationContext, change: ObservedChange, policy: RelationPolicy
) -> tuple[RelationEventVo, ...]:
    """끝점 명제의 변화에 그 명제에 직접 걸린 관계만 반응합니다. 이웃의 이웃으로 번지지 않습니다."""
    reaction = policy.reactions[change.change]
    events: list[RelationEventVo] = []
    for edge in _open_touching(context, change.proposition):
        events += _react(context, reaction, edge, change, policy)
    return tuple(events)


def rejected_evidence(events: Sequence[RelationEventVo]) -> frozenset[tuple[RelationEdgeVo, str]]:
    """사람이 기각한 관계마다, 기각 직전에 그 관계를 제안한 근거를 모읍니다."""
    asserted: dict[RelationEdgeVo, str] = {}
    rejected: set[tuple[RelationEdgeVo, str]] = set()
    for event in events:
        if event.type is RelationEventType.ASSERTED:
            asserted[event.edge] = event.reason
        elif event.type is RelationEventType.REJECTED and event.edge in asserted:
            rejected.add((event.edge, asserted[event.edge]))
    return frozenset(rejected)


def rejudge_relation(context: RelationContext, edge: RelationEdgeVo, keep: bool) -> RelationEventVo:
    """재판정 결과를 기록합니다. 사람이 판단한 관계는 차이만 남깁니다."""
    if context.states[edge].human_decided:
        return context.event(RelationEventType.DIFF_FOR_REVIEW, edge, reason="REJUDGE", keep=keep)
    return context.event(RelationEventType.REJUDGED, edge, keep=keep)


def withdraw_relation(
    context: RelationContext, edge: RelationEdgeVo, evidence: str
) -> RelationEventVo:
    """발화를 근거로 관계를 철회합니다. 사람이 판단한 관계는 차이만 남깁니다."""
    if context.states[edge].human_decided:
        return context.event(RelationEventType.DIFF_FOR_REVIEW, edge, reason="WITHDRAW")
    return context.event(RelationEventType.WITHDRAWN, edge, reason=evidence)


def decide_relation(
    context: RelationContext, edge: RelationEdgeVo, approve: bool
) -> RelationEventVo:
    type_ = RelationEventType.APPROVED if approve else RelationEventType.REJECTED
    return context.event(type_, edge)


def _react(
    context: RelationContext,
    reaction: Reaction,
    edge: RelationEdgeVo,
    change: ObservedChange,
    policy: RelationPolicy,
) -> list[RelationEventVo]:
    if reaction is Reaction.KEEP:
        return []
    if reaction is Reaction.REJUDGE:
        return [context.event(RelationEventType.FLAGGED, edge, reason=change.change)]
    if reaction is Reaction.INVALIDATE:
        return [context.event(RelationEventType.INVALIDATED, edge, reason=change.change)]
    if reaction is Reaction.REVALIDATE:
        fits = policy.accepts(edge.kind, context.kinds[edge.source], context.kinds[edge.target])
        type_ = RelationEventType.FLAGGED if fits else RelationEventType.INVALIDATED
        return [
            context.event(
                type_, edge, reason=f"{change.change}:{'FITS' if fits else 'ENDPOINT_KIND'}"
            )
        ]
    return _repoint(context, edge, change, policy)


def _repoint(
    context: RelationContext, edge: RelationEdgeVo, change: ObservedChange, policy: RelationPolicy
) -> list[RelationEventVo]:
    """원래 관계를 무효로 하고, 옮긴 관계가 끝점 표에 맞고 기각된 적 없을 때만 새로 제안합니다."""
    if change.into is None:
        raise ValueError("병합에는 남는 명제가 필요합니다")
    source = change.into if edge.source == change.proposition else edge.source
    target = change.into if edge.target == change.proposition else edge.target
    events = [context.event(RelationEventType.INVALIDATED, edge, reason="MERGED")]
    if source == target:
        return events
    moved = RelationEdgeVo(source, target, edge.kind)
    current = context.states.get(moved)
    fits = policy.accepts(moved.kind, context.kinds[source], context.kinds[target])
    rejected = (moved, "MERGED") in context.rejected_evidence
    if fits and not rejected and (current is None or current.status.is_closed()):
        events.append(
            context.event(RelationEventType.ASSERTED, moved, reason="MERGED", origin=edge)
        )
    return events


def _open_touching(context: RelationContext, proposition: str) -> list[RelationEdgeVo]:
    """명제에 걸린 열린 관계입니다. 다른 끝점이 닫혀 이번 cycle 에 보이지 않으면 뺍니다.

    스냅숏은 열린 명제만 싣습니다. 닫힌 끝점은 종류도 판도 없어 다시 판정할 수 없습니다.
    """
    return [
        edge
        for edge, state in context.states.items()
        if proposition in (edge.source, edge.target)
        and not state.status.is_closed()
        and edge.source in context.revisions
        and edge.target in context.revisions
    ]
