from collections.abc import Sequence

from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.lifecycle import (
    ObservedChange,
    RelationContext,
    decide_relation,
    propose_relation,
    react_to_change,
    rejudge_relation,
    withdraw_relation,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    EndpointChange,
    RelationEdge,
    RelationEvent,
    RelationEventType,
    RelationStatus,
    fold_relation_events,
)
from heymoa.infrastructure.policies.loading import load_policies

_KINDS = {
    "action": ProposalKind.ACTION_ITEM,
    "decision": ProposalKind.DECISION,
    "insight": ProposalKind.INSIGHT,
    "issue": ProposalKind.ISSUE,
    "survivor": ProposalKind.DECISION,
}
_IMPLEMENTS = RelationEdge("action", "decision", "IMPLEMENTS")
_SUPPORTS = RelationEdge("insight", "decision", "SUPPORTS")


def _policy(**changes: object) -> RelationPolicy:
    return load_policies().relations.model_copy(update=changes)


def _context(
    events: Sequence[RelationEvent], kinds: dict[str, ProposalKind] | None = None
) -> RelationContext:
    return RelationContext(fold_relation_events(events), kinds or _KINDS, {})


def _seeded(*edges: RelationEdge) -> list[RelationEvent]:
    events: list[RelationEvent] = []
    for edge in edges:
        events += propose_relation(_context(events), edge, "seed", _policy())
    return events


def _after(
    events: list[RelationEvent],
    change: ObservedChange,
    kinds: dict[str, ProposalKind] | None = None,
) -> dict[RelationEdge, object]:
    added = react_to_change(_context(events, kinds), change, _policy())
    return dict(fold_relation_events([*events, *added]))


def test_보강은_관계를_유지합니다() -> None:
    events = _seeded(_IMPLEMENTS)
    assert (
        react_to_change(
            _context(events), ObservedChange("decision", EndpointChange.AMEND), _policy()
        )
        == ()
    )


def test_정정은_직접_걸린_관계만_재확인으로_표시합니다() -> None:
    events = _seeded(_IMPLEMENTS, _SUPPORTS)
    added = react_to_change(
        _context(events), ObservedChange("action", EndpointChange.CORRECT), _policy()
    )
    assert [event.edge for event in added] == [_IMPLEMENTS]


def test_철회된_끝점의_관계는_무효입니다() -> None:
    events = _seeded(_IMPLEMENTS)
    added = react_to_change(
        _context(events), ObservedChange("decision", EndpointChange.RETRACT), _policy()
    )
    assert fold_relation_events([*events, *added])[_IMPLEMENTS].status is RelationStatus.INVALID


def test_허용_끝점_밖으로_종류가_바뀌면_무효입니다() -> None:
    events = _seeded(_IMPLEMENTS)
    kinds = {**_KINDS, "decision": ProposalKind.ISSUE}
    added = react_to_change(
        _context(events, kinds), ObservedChange("decision", EndpointChange.KIND_CHANGE), _policy()
    )
    assert added[0].type is RelationEventType.INVALIDATED


def test_병합은_남는_명제로_관계를_옮깁니다() -> None:
    events = _seeded(_IMPLEMENTS)
    change = ObservedChange("decision", EndpointChange.MERGE, into="survivor")
    added = react_to_change(_context(events), change, _policy())
    assert (
        fold_relation_events([*events, *added])[
            RelationEdge("action", "survivor", "IMPLEMENTS")
        ].status
        is RelationStatus.PROPOSED
    )


def test_사람이_기각한_관계를_발화_철회가_덮지_않습니다() -> None:
    events = _seeded(_IMPLEMENTS)
    events.append(decide_relation(_context(events), _IMPLEMENTS, approve=False))
    assert (
        withdraw_relation(_context(events), _IMPLEMENTS, "상관없어요").type
        is RelationEventType.DIFF_FOR_REVIEW
    )


def test_사람이_승인한_관계를_재판정이_덮지_않습니다() -> None:
    events = _seeded(_IMPLEMENTS)
    events.append(decide_relation(_context(events), _IMPLEMENTS, approve=True))
    assert (
        rejudge_relation(_context(events), _IMPLEMENTS, keep=False).type
        is RelationEventType.DIFF_FOR_REVIEW
    )


def test_기각한_근거로는_다시_제안하지_않습니다() -> None:
    context = RelationContext({}, _KINDS, {}, frozenset({(_IMPLEMENTS, "seed")}))
    assert propose_relation(context, _IMPLEMENTS, "seed", _policy()) == ()


def test_대체_신호가_꺼져_있으면_반박이_다른_관계를_건드리지_않습니다() -> None:
    events = _seeded(_IMPLEMENTS)
    added = propose_relation(
        _context(events), RelationEdge("insight", "decision", "CHALLENGES"), "new", _policy()
    )
    assert [event.type for event in added] == [RelationEventType.ASSERTED]


def test_대체_신호를_켜면_결정의_다른_관계를_재확인합니다() -> None:
    events = _seeded(_IMPLEMENTS)
    policy = _policy(supersession_kinds=frozenset({"CHALLENGES"}))
    added = propose_relation(
        _context(events), RelationEdge("insight", "decision", "CHALLENGES"), "new", policy
    )
    assert added[-1].edge == _IMPLEMENTS
