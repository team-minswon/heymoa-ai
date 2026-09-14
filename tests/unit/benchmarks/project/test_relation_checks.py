"""회의 → 프로젝트 관계 기록을 케이스 `expect/` 에 비추는 규칙 층입니다.

기록 줄은 자리가 남기는 JSON 모양 그대로 손으로 만듭니다. 규칙마다 통과·위반·미적용을 한 줄씩 봅니다.
"""

from dataclasses import replace
from typing import Any

import pytest

from benchmarks.grading.rule_checks import Verdict
from benchmarks.project.cases import RelationCase, read_relation_case
from benchmarks.project.expectations import ProjectRelationExpectation
from benchmarks.project.relation_checks import check_relation_row
from tests.paths import DATASETS

FOLDER = DATASETS / "samples" / "synthetic-meeting-project-relation-cases-26"
PRICE = read_relation_case(FOLDER / "01-orbit-price-replaces.json")
"""D1(…AJNM) → 가격 결정(…AKHR) REPLACES·PROPOSED 가 필수, 할인 결정(…AKHS) 은 금지, 할 일 변경 없음."""
ROLLBACK = read_relation_case(FOLDER / "09-rollback-completed.json")
"""…D0SM → 할 일(…D1NR) COMPLETED 변경이 필수입니다."""
ASSIGNEE = read_relation_case(FOLDER / "15-rollback-assignee-only.json")
"""…EVCM → 할 일(…EW8R) 담당을 이 회의 화자 「지원」으로 바꾸는 변경이 필수입니다."""

SOURCE = "000000030AJNM"
TARGET = "000000030AKHR"
OTHER = "000000030AKHS"


def _relation(**fields: Any) -> dict[str, Any]:
    relation = {
        "source": {"id": SOURCE, "revision": 1},
        "target": {"id": TARGET, "revision": 1, "category": "APPROVED"},
        "target_kind": "DECISION",
        "kind": "REPLACES",
        "judgment": "PROPOSED",
        "reason": "가격을 바꿨습니다",
        "conditions": None,
        "citations": ["000000030AJJM"],
        "label": "대체",
        "definition_version": 1,
        "ends_target": True,
    }
    return relation | fields


def _change(source: str, target: str, **fields: Any) -> dict[str, Any]:
    change: dict[str, Any] = {
        "proposal": {"id": source, "revision": 1},
        "target": {"id": target, "revision": 1, "category": "APPROVED"},
        "status": None,
        "assignee": None,
        "due": None,
        "reason": "바꿨습니다",
        "citations": [],
    }
    return change | fields


def _row(*relations: dict[str, Any], changes: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    return {"ok": True, "relations": list(relations), "task_changes": list(changes), "dropped": []}


def _expect(case: RelationCase, part: str, **overrides: Any) -> RelationCase:
    body = case.expectation.model_dump(by_alias=True, exclude_unset=True)
    body[part] = {**body[part], **overrides}
    return replace(case, expectation=ProjectRelationExpectation.model_validate(body))


_TO_OTHER = {"id": OTHER, "revision": 1, "category": "APPROVED"}
_COMPLETED = _change(
    "000000030D0SM", "000000030D1NR", status="COMPLETED", citations=["000000030D0PK"]
)
_ASSIGNED = _change(
    "000000030EVCM",
    "000000030EW8R",
    assignee={"value": {"speaker_id": "지원"}},
    citations=["000000030EV9K"],
)

TABLE = [
    ("required_pairs", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("required_pairs", PRICE, _row(), Verdict.VIOLATION),
    ("required_pairs", _expect(PRICE, "relations", pairs=[]), _row(), Verdict.NOT_APPLIED),
    ("pair_kinds", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("pair_kinds", PRICE, _row(_relation(kind="CONFLICTS_WITH")), Verdict.VIOLATION),
    ("pair_kinds", PRICE, _row(), Verdict.NOT_APPLIED),
    ("pair_judgments", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("pair_judgments", PRICE, _row(_relation(judgment="UNCERTAIN")), Verdict.VIOLATION),
    ("pair_judgments", PRICE, _row(), Verdict.NOT_APPLIED),
    ("pair_citations", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("pair_citations", PRICE, _row(_relation(citations=["000000030AJJH"])), Verdict.VIOLATION),
    ("pair_citations", PRICE, _row(), Verdict.NOT_APPLIED),
    ("forbidden_pairs", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("forbidden_pairs", PRICE, _row(_relation(target=_TO_OTHER)), Verdict.VIOLATION),
    ("forbidden_pairs", _expect(PRICE, "relations", forbid=[]), _row(), Verdict.NOT_APPLIED),
    ("exact_pairs", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("exact_pairs", PRICE, _row(_relation(), _relation(target=_TO_OTHER)), Verdict.VIOLATION),
    (
        "exact_pairs",
        _expect(PRICE, "relations", exact_pairs=False),
        _row(_relation()),
        Verdict.NOT_APPLIED,
    ),
    ("citations_in_input", PRICE, _row(_relation()), Verdict.SATISFIED),
    (
        "citations_in_input",
        PRICE,
        _row(_relation(citations=["000000030ZZZZ"])),
        Verdict.VIOLATION,
    ),
    ("citations_in_input", PRICE, _row(), Verdict.NOT_APPLIED),
    ("task_changes", ROLLBACK, _row(changes=(_COMPLETED,)), Verdict.SATISFIED),
    ("task_changes", ROLLBACK, _row(), Verdict.VIOLATION),
    ("task_changes", PRICE, _row(), Verdict.NOT_APPLIED),
    ("task_changes", ASSIGNEE, _row(changes=(_ASSIGNED,)), Verdict.SATISFIED),
    (
        "task_changes",
        ASSIGNEE,
        _row(changes=(_ASSIGNED | {"assignee": {"value": {"speaker_id": "성호"}}},)),
        Verdict.VIOLATION,
    ),
    ("exact_changes", PRICE, _row(), Verdict.SATISFIED),
    (
        "exact_changes",
        PRICE,
        _row(changes=(_change(SOURCE, TARGET, status="COMPLETED"),)),
        Verdict.VIOLATION,
    ),
    (
        "exact_changes",
        _expect(PRICE, "task_changes", exact_changes=False),
        _row(),
        Verdict.NOT_APPLIED,
    ),
    (
        "exact_changes",
        ROLLBACK,
        _row(changes=(_COMPLETED | {"due": {"value": None}},)),
        Verdict.VIOLATION,
    ),
    ("definition_accepts", PRICE, _row(_relation()), Verdict.SATISFIED),
    ("definition_accepts", PRICE, _row(_relation(kind="COMPLETES")), Verdict.VIOLATION),
    ("definition_accepts", PRICE, _row(_relation(definition_version=2)), Verdict.NOT_APPLIED),
]


@pytest.mark.parametrize(
    ("rule", "case", "row", "verdict"),
    TABLE,
    ids=[f"{rule}-{verdict.value}-{index}" for index, (rule, _, _, verdict) in enumerate(TABLE)],
)
def test_관계_규칙(rule: str, case: RelationCase, row: dict[str, Any], verdict: Verdict) -> None:
    checks = {check.rule: check.verdict for check in check_relation_row(row, case)}
    assert checks[rule] is verdict


def test_실패한_줄은_모든_규칙이_미적용이다() -> None:
    checks = check_relation_row({"ok": False, "error": "터짐"}, PRICE)
    assert {check.verdict for check in checks} == {Verdict.NOT_APPLIED}
