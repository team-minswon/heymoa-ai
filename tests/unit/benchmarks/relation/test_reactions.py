from dataclasses import replace
from pathlib import Path

import pytest

from benchmarks.relation.ledger import EdgeKey, EventType, Status
from benchmarks.relation.reactions import EdgeLedger, EndpointChange, load_lifecycle
from benchmarks.retrieval.relation_rules import RULES_PATH, default_rule_set

pytestmark = pytest.mark.benchmark

_KINDS = {"action": "ACTION_ITEM", "decision": "DECISION", "insight": "INSIGHT", "dup": "DECISION"}
_EDGE = EdgeKey("action", "decision", "IMPLEMENTS")


def _ledger(supersession: bool = True) -> EdgeLedger:
    lifecycle = load_lifecycle()
    if not supersession:
        lifecycle = replace(lifecycle, supersession_relations=frozenset())
    ledger = EdgeLedger(lifecycle, default_rule_set(), _KINDS)
    ledger.assert_edge(_EDGE, "seed")
    return ledger


def _status(ledger: EdgeLedger, key: EdgeKey = _EDGE) -> Status:
    return ledger.states()[key].status


def test_amend_keeps_the_edge() -> None:
    ledger = _ledger()
    ledger.change_endpoint(EndpointChange("AMEND", "decision"))
    assert _status(ledger) is Status.ACTIVE


def test_correct_flags_the_edge_for_rejudging() -> None:
    ledger = _ledger()
    ledger.change_endpoint(EndpointChange("CORRECT", "decision"))
    assert _status(ledger) is Status.FLAGGED


def test_kind_change_outside_the_endpoint_table_invalidates() -> None:
    ledger = _ledger()
    ledger.change_endpoint(EndpointChange("KIND_CHANGE", "decision", new_kind="ISSUE"))
    assert _status(ledger) is Status.INVALID


def test_merge_moves_the_edge_to_the_survivor() -> None:
    ledger = _ledger()
    ledger.change_endpoint(EndpointChange("MERGE", "decision", into="dup"))
    assert _status(ledger, EdgeKey("action", "dup", "IMPLEMENTS")) is Status.ACTIVE


def test_ai_withdrawal_does_not_overturn_a_human_rejection() -> None:
    ledger = _ledger()
    ledger.decide(_EDGE, approve=False)
    ledger.withdraw(_EDGE, "그건 상관없어요")
    assert ledger.events[-1].type is EventType.DIFF_FOR_REVIEW


def test_rejected_edge_is_not_reproposed_on_the_same_evidence() -> None:
    ledger = _ledger()
    ledger.decide(_EDGE, approve=False, evidence="seed")
    ledger.assert_edge(_EDGE, "seed")
    assert ledger.blocked_reproposals == 1


def test_challenge_to_a_decision_flags_its_other_edges_when_configured() -> None:
    ledger = _ledger()
    ledger.assert_edge(EdgeKey("insight", "decision", "CHALLENGES"), "new")
    assert _status(ledger) is Status.FLAGGED


def test_events_never_read_flagged_edges() -> None:
    ledger = _ledger()
    ledger.change_endpoint(EndpointChange("CORRECT", "decision"))
    assert _EDGE not in ledger.event_edges()


def test_lifecycle_must_cover_every_change_kind(tmp_path: Path) -> None:
    path = tmp_path / "rules.yml"
    path.write_text(
        RULES_PATH.read_text(encoding="utf-8").replace("    MERGE: repoint\n", ""), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="endpoint_changes"):
        load_lifecycle(path)
