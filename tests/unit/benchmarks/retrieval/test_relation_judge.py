import json

import pytest

from benchmarks.retrieval.relation import Edge, RelationQuery
from benchmarks.retrieval.relation_judge import build_shortlist, grade_links, output_schema

pytestmark = pytest.mark.benchmark

_KINDS = {"decision": "DECISION", "issue": "ISSUE", "report": "STATUS_REPORT", "linked": "DECISION"}
_QUERY = RelationQuery(
    "q",
    "note",
    "ACTION_ITEM",
    "배포 스크립트를 고칩니다",
    "제가 고칠게요",
    "IMPLEMENTS",
    frozenset({"decision"}),
)


def _raw(*links: tuple[str, str]) -> str:
    return json.dumps({"links": [{"from": "P1", "to": [{"id": i, "kind": k} for i, k in links]}]})


def test_gold_target_with_gold_kind_is_a_hit() -> None:
    assert grade_links(_raw(("S1", "IMPLEMENTS")), _QUERY, ("decision", "issue"), _KINDS).hit_strict


def test_relation_to_forbidden_target_kind_is_a_violation() -> None:
    grade = grade_links(_raw(("S2", "IMPLEMENTS")), _QUERY, ("decision", "issue"), _KINDS)
    assert grade.violations == ("ENDPOINT_KIND",)


def test_two_kinds_on_one_pair_break_disjointness() -> None:
    raw = _raw(("S1", "IMPLEMENTS"), ("S1", "ADDRESSES"))
    assert "DISJOINT_KINDS" in grade_links(raw, _QUERY, ("decision",), _KINDS).violations


def test_graph_neighbor_is_appended_after_fused_slots() -> None:
    edges = (Edge("decision", "linked", "SUPPORTS"),)
    members = frozenset(_KINDS)
    shortlist = build_shortlist(_QUERY, (("decision", "report", "issue"),), _KINDS, members, edges)
    assert shortlist == ("decision", "issue", "linked")


def test_schema_without_analysis_only_holds_links() -> None:
    assert list(output_schema(False)["schema"]["properties"]) == ["links"]
