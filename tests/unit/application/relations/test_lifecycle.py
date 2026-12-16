from collections.abc import Sequence

from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.lifecycle import (
    ObservedChange,
    RelationContext,
    decide_relation,
    propose_relation,
    react_to_change,
    rejected_evidence,
    rejudge_relation,
    withdraw_relation,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import (
    EndpointChange,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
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
_IMPLEMENTS = RelationEdgeVo("action", "decision", "IMPLEMENTS")
_SUPPORTS = RelationEdgeVo("insight", "decision", "SUPPORTS")


def _policy(**changes: object) -> RelationPolicy:
    return load_policies().relations.model_copy(update=changes)


def _context(
    events: Sequence[RelationEventVo], kinds: dict[str, ProposalKind] | None = None
) -> RelationContext:
    kinds = kinds or _KINDS
    return RelationContext(
        fold_relation_events(events), kinds, dict.fromkeys(kinds, 1), rejected_evidence(events)
    )


def _seeded(*edges: RelationEdgeVo) -> list[RelationEventVo]:
    events: list[RelationEventVo] = []
    for edge in edges:
        events += propose_relation(_context(events), edge, "seed", _policy())
    return events


def _after(
    events: list[RelationEventVo],
    change: ObservedChange,
    kinds: dict[str, ProposalKind] | None = None,
) -> dict[RelationEdgeVo, object]:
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


def test_닫혀서_스냅숏에_없는_끝점의_관계는_반응하지_않습니다() -> None:
    events = _seeded(_IMPLEMENTS)
    without_decision = {key: kind for key, kind in _KINDS.items() if key != "decision"}
    added = react_to_change(
        _context(events, without_decision),
        ObservedChange("action", EndpointChange.CORRECT),
        _policy(),
    )
    assert added == ()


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
            RelationEdgeVo("action", "survivor", "IMPLEMENTS")
        ].status
        is RelationStatus.PROPOSED
    )


def test_병합으로_끝점_표를_벗어나면_옮기지_않습니다() -> None:
    kinds = {**_KINDS, "issue_survivor": ProposalKind.ISSUE}
    events = _seeded(_IMPLEMENTS)
    change = ObservedChange("decision", EndpointChange.MERGE, into="issue_survivor")
    added = react_to_change(_context(events, kinds), change, _policy())
    assert [event.type for event in added] == [RelationEventType.INVALIDATED]


def test_기각된_병합_관계는_다시_병합해도_제안하지_않습니다() -> None:
    moved = RelationEdgeVo("action", "survivor", "IMPLEMENTS")
    events = _seeded(_IMPLEMENTS)
    change = ObservedChange("decision", EndpointChange.MERGE, into="survivor")
    events += react_to_change(_context(events), change, _policy())
    events.append(decide_relation(_context(events), moved, approve=False))
    other = RelationEdgeVo("action", "dup", "IMPLEMENTS")
    kinds = {**_KINDS, "dup": ProposalKind.DECISION}
    events += propose_relation(_context(events, kinds), other, "seed", _policy())
    again = ObservedChange("dup", EndpointChange.MERGE, into="survivor")
    added = react_to_change(_context(events, kinds), again, _policy())
    assert [event.type for event in added] == [RelationEventType.INVALIDATED]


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
    context = RelationContext(
        {}, _KINDS, dict.fromkeys(_KINDS, 1), frozenset({(_IMPLEMENTS, "seed")})
    )
    assert propose_relation(context, _IMPLEMENTS, "seed", _policy()) == ()


def test_대체_신호가_꺼져_있으면_반박이_다른_관계를_건드리지_않습니다() -> None:
    events = _seeded(_IMPLEMENTS)
    added = propose_relation(
        _context(events), RelationEdgeVo("insight", "decision", "CHALLENGES"), "new", _policy()
    )
    assert [event.type for event in added] == [RelationEventType.ASSERTED]


def test_대체_신호를_켜면_결정의_다른_관계를_재확인합니다() -> None:
    events = _seeded(_IMPLEMENTS)
    policy = _policy(supersession_kinds=frozenset({"CHALLENGES"}))
    added = propose_relation(
        _context(events), RelationEdgeVo("insight", "decision", "CHALLENGES"), "new", policy
    )
    assert added[-1].edge == _IMPLEMENTS
