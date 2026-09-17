from pathlib import Path

import pytest

from benchmarks.retrieval.relation import (
    Edge,
    allowed_target_kinds,
    graph_neighbors,
    load_relation_set,
    reserve_by_kind,
    weighted_rrf,
)
from benchmarks.retrieval.relation_grid import grid_configs

pytestmark = pytest.mark.benchmark

_DATA = (
    Path(__file__).parents[4] / "benchmarks/retrieval/resources/relation-retrieval-synthetic.json"
)
_EDGES = (
    Edge("action", "decision", "IMPLEMENTS"),
    Edge("insight", "decision", "SUPPORTS"),
    Edge("evidence", "insight", "SUPPORTS"),
)


def test_weight_moves_second_lane_ahead() -> None:
    assert weighted_rrf(((("a", "b"), 1.0), (("b", "a"), 3.0)), 60)[0] == "b"


def test_forward_follows_stored_direction() -> None:
    assert graph_neighbors(("action",), _EDGES, 1, "forward") == ("decision",)


def test_reverse_reads_incoming_edges() -> None:
    assert graph_neighbors(("decision",), _EDGES, 1, "reverse") == ("action", "insight")


def test_support_of_support_is_not_expanded() -> None:
    assert "decision" not in graph_neighbors(("evidence",), _EDGES, 2, "forward")


def test_reserve_keeps_best_of_each_kind_in_rank_order() -> None:
    kinds = {"d1": "DECISION", "d2": "DECISION", "i1": "ISSUE"}
    assert reserve_by_kind(("d1", "d2", "i1"), kinds, frozenset(kinds.values()), 1) == ("d1", "i1")


def test_action_item_can_only_point_at_decision_or_issue_like_targets() -> None:
    assert allowed_target_kinds("ACTION_ITEM") == {"DECISION", "ISSUE", "QUESTION"}


def test_synthetic_set_satisfies_endpoint_table() -> None:
    assert sum(len(note.queries) for note in load_relation_set(_DATA)) == 35


def test_single_lane_configs_do_not_vary_fusion_constant() -> None:
    single = [c for c in grid_configs(("e5",), ()) if c.graph_direction is None]
    assert {c.rrf_k for c in single} == {60}
