"""프로젝트 개념 요약 기록을 케이스 `expect/` 에 비추는 규칙 층입니다.

기록 줄은 자리가 남기는 JSON 모양 그대로 손으로 만듭니다. 규칙마다 통과·위반·미적용을 한 줄씩 봅니다.
"""

from dataclasses import replace
from typing import Any

import pytest

from benchmarks.grading.rule_checks import Verdict
from benchmarks.project.cases import SummaryCase, read_summary_case
from benchmarks.project.expectations import ProjectSummaryExpectation
from benchmarks.project.summary_checks import check_summary_row
from tests.paths import DATASETS

FOLDER = DATASETS / "samples" / "synthetic-project-summary-cases-24"
KINDS = read_summary_case(FOLDER / "05-kinds-payguard.json")
"""여섯 항목이 네 섹션에 반드시 실려야 합니다. 항목 …JV·K0·K5·KA·KF·KM 의 근거는 다음 id(…JW·K1·K6·KB·KG·KN)입니다."""
DESCRIPTION = read_summary_case(FOLDER / "01-description-deploy.json")
"""설명만 있습니다. 설명 출처 revision 3, 목적·범위에 「스테이징」과 「운영|범위」, 「금요일까지 완료」 금지."""
EMPTY = read_summary_case(FOLDER / "03-empty-null.json")
"""원본이 없어 요약 불가이고 문장 0, 사유에 「원본|근거」입니다."""
REPLACED = read_summary_case(FOLDER / "09-replaced-price.json")
"""대체된 옛 가격(…NE)은 출처 금지, 현재 가격은 …NK(revision 2, 근거 …NM)입니다."""
INCOMPLETE = read_summary_case(FOLDER / "17-incomplete-empty.json")
LARGE = read_summary_case(FOLDER / "19-large-commerce.json")
TASKS = read_summary_case(FOLDER / "15-task-deploy.json")


def _approved(item: str, evidence: str, revision: int = 1) -> dict[str, Any]:
    return {
        "item": {"id": item, "revision": revision, "category": "APPROVED"},
        "evidence": [evidence],
    }


def _statement(section: str, *sources: dict[str, Any], text: str = "설명") -> dict[str, Any]:
    return {"section": section, "title": "제목", "explanation": text, "sources": list(sources)}


def _summary(*statements: dict[str, Any], unavailable: str | None = None) -> dict[str, Any]:
    body = {
        "statements": list(statements),
        "criteria": "현재 승인본",
        "unavailable_reason": unavailable,
    }
    return {"ok": True, "summary": body}


def _failure(code: str) -> dict[str, Any]:
    return {"ok": False, "error": code, "failure": {"code": code, "detail": "실패"}}


def _expect(case: SummaryCase, **overrides: Any) -> SummaryCase:
    body = case.expectation.model_dump(exclude_unset=True) | overrides
    return replace(case, expectation=ProjectSummaryExpectation.model_validate(body))


_SCOPE = _statement("PURPOSE_SCOPE", _approved("0000000HQGPJV", "0000000HQGPJW"))
_CONCEPT = _statement("CONCEPTS", _approved("0000000HQGPK0", "0000000HQGPK1"))
_DIRECTION = _statement(
    "DIRECTION",
    _approved("0000000HQGPK5", "0000000HQGPK6"),
    _approved("0000000HQGPKA", "0000000HQGPKB"),
)
_QUESTIONS = _statement(
    "OPEN_QUESTIONS",
    _approved("0000000HQGPKF", "0000000HQGPKG"),
    _approved("0000000HQGPKM", "0000000HQGPKN"),
)
COVERED = _summary(_SCOPE, _CONCEPT, _DIRECTION, _QUESTIONS)
_SHORT = _summary(
    _SCOPE,
    _CONCEPT,
    _statement("DIRECTION", _approved("0000000HQGPK5", "0000000HQGPK6")),
    _QUESTIONS,
)


def _covered_with(statement: dict[str, Any]) -> dict[str, Any]:
    return _summary(_SCOPE, _CONCEPT, statement, _QUESTIONS)


def _described(text: str, revision: int = 3) -> dict[str, Any]:
    return _summary(_statement("PURPOSE_SCOPE", {"revision": revision}, text=text))


_SCOPED = _described("스테이징 준비를 자동화하고 운영 배포는 범위 밖입니다.")
_NO_REASON = _summary(unavailable="설명할 원본 근거가 없습니다.")

TABLE = [
    ("must_cover", KINDS, COVERED, Verdict.SATISFIED),
    ("must_cover", KINDS, _SHORT, Verdict.VIOLATION),
    ("must_cover", DESCRIPTION, _SCOPED, Verdict.NOT_APPLIED),
    (
        "must_not_cover",
        _expect(KINDS, must_not_cover={"DIRECTION": ["0000000HQGPKF"]}),
        COVERED,
        Verdict.SATISFIED,
    ),
    (
        "must_not_cover",
        _expect(KINDS, must_not_cover={"DIRECTION": ["0000000HQGPKA"]}),
        COVERED,
        Verdict.VIOLATION,
    ),
    ("must_not_cover", KINDS, COVERED, Verdict.NOT_APPLIED),
    (
        "must_not_source",
        REPLACED,
        _summary(_statement("DIRECTION", _approved("0000000HQGPNK", "0000000HQGPNM", 2))),
        Verdict.SATISFIED,
    ),
    (
        "must_not_source",
        REPLACED,
        _summary(_statement("DIRECTION", _approved("0000000HQGPNE", "0000000HQGPNF"))),
        Verdict.VIOLATION,
    ),
    ("must_not_source", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("must_mention", DESCRIPTION, _SCOPED, Verdict.SATISFIED),
    ("must_mention", DESCRIPTION, _described("운영 배포는 범위 밖입니다."), Verdict.VIOLATION),
    ("must_mention", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("must_not_mention", DESCRIPTION, _SCOPED, Verdict.SATISFIED),
    (
        "must_not_mention",
        DESCRIPTION,
        _described("스테이징은 금요일까지 완료합니다."),
        Verdict.VIOLATION,
    ),
    ("must_not_mention", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("unavailable", EMPTY, _NO_REASON, Verdict.SATISFIED),
    ("unavailable", EMPTY, _SCOPED, Verdict.VIOLATION),
    ("unavailable", INCOMPLETE, _failure("NEW_SOURCE_REQUIRED"), Verdict.NOT_APPLIED),
    ("unavailable_reason", EMPTY, _NO_REASON, Verdict.SATISFIED),
    ("unavailable_reason", EMPTY, _summary(unavailable="요약할 수 없습니다."), Verdict.VIOLATION),
    ("unavailable_reason", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("statement_count", EMPTY, _NO_REASON, Verdict.SATISFIED),
    ("statement_count", EMPTY, _SCOPED, Verdict.VIOLATION),
    ("statement_count", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("expected_error", INCOMPLETE, _failure("NEW_SOURCE_REQUIRED"), Verdict.SATISFIED),
    ("expected_error", INCOMPLETE, _NO_REASON, Verdict.VIOLATION),
    ("expected_error", KINDS, _failure("GENERATION_FAILED"), Verdict.VIOLATION),
    ("expected_error", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("summary_absent", INCOMPLETE, _failure("NEW_SOURCE_REQUIRED"), Verdict.SATISFIED),
    ("summary_absent", INCOMPLETE, _NO_REASON, Verdict.VIOLATION),
    ("summary_absent", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("evidence_subset_of_input", KINDS, COVERED, Verdict.SATISFIED),
    (
        "evidence_subset_of_input",
        KINDS,
        _covered_with(_statement("DIRECTION", _approved("0000000HQGPKA", "0000000HQGPZZ"))),
        Verdict.VIOLATION,
    ),
    (
        "evidence_subset_of_input",
        _expect(KINDS, evidence_subset_of_input=False),
        COVERED,
        Verdict.NOT_APPLIED,
    ),
    ("evidence_subset_of_source_item", KINDS, COVERED, Verdict.SATISFIED),
    (
        "evidence_subset_of_source_item",
        KINDS,
        _covered_with(_statement("DIRECTION", _approved("0000000HQGPKA", "0000000HQGPK1"))),
        Verdict.VIOLATION,
    ),
    (
        "evidence_subset_of_source_item",
        _expect(KINDS, evidence_subset_of_source_item=False),
        COVERED,
        Verdict.NOT_APPLIED,
    ),
    ("source_revision_matches_input", KINDS, COVERED, Verdict.SATISFIED),
    (
        "source_revision_matches_input",
        KINDS,
        _covered_with(_statement("DIRECTION", _approved("0000000HQGPKA", "0000000HQGPKB", 2))),
        Verdict.VIOLATION,
    ),
    ("source_revision_matches_input", EMPTY, _NO_REASON, Verdict.NOT_APPLIED),
    ("description_source_revision", DESCRIPTION, _SCOPED, Verdict.SATISFIED),
    (
        "description_source_revision",
        DESCRIPTION,
        _described("스테이징 운영", revision=2),
        Verdict.VIOLATION,
    ),
    ("description_source_revision", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("minimum_input_items", LARGE, _NO_REASON, Verdict.SATISFIED),
    ("minimum_input_items", _expect(KINDS, minimum_input_items=40), COVERED, Verdict.VIOLATION),
    ("minimum_input_items", KINDS, COVERED, Verdict.NOT_APPLIED),
    ("task_status", TASKS, COVERED, Verdict.NOT_APPLIED),
    ("forbid", DESCRIPTION, _SCOPED, Verdict.NOT_APPLIED),
]


@pytest.mark.parametrize(
    ("rule", "case", "row", "verdict"),
    TABLE,
    ids=[f"{rule}-{verdict.value}-{index}" for index, (rule, _, _, verdict) in enumerate(TABLE)],
)
def test_요약_규칙(rule: str, case: SummaryCase, row: dict[str, Any], verdict: Verdict) -> None:
    checks = {check.rule: check.verdict for check in check_summary_row(row, case)}
    assert checks[rule] is verdict


def test_터진_줄은_모든_규칙이_미적용이다() -> None:
    checks = check_summary_row({"ok": False, "error": "RuntimeError: 터짐"}, KINDS)
    assert {check.verdict for check in checks} == {Verdict.NOT_APPLIED}


def test_의미로_판정할_기대는_판정자_몫으로_표시한다() -> None:
    checks = {check.rule: check for check in check_summary_row(_SCOPED, DESCRIPTION)}
    assert checks["forbid"].needs_judge
