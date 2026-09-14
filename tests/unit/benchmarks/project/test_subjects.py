"""프로젝트 두 자리의 기록 한 줄을 판정 단위로 푸는지 봅니다."""

from typing import Any

from benchmarks.project.cases import read_relation_case, read_summary_case
from benchmarks.project.subjects import project_relation_subjects, project_summary_subjects
from tests.paths import DATASETS

PRICE = read_relation_case(
    DATASETS
    / "samples"
    / "synthetic-meeting-project-relation-cases-26"
    / "01-orbit-price-replaces.json"
)
KINDS = read_summary_case(
    DATASETS / "samples" / "synthetic-project-summary-cases-24" / "05-kinds-payguard.json"
)


def _relation_row() -> dict[str, Any]:
    relation = {
        "source": {"id": "000000030AJNM", "revision": 1},
        "target": {"id": "000000030AKHR", "revision": 1, "category": "APPROVED"},
        "kind": "REPLACES",
        "judgment": "PROPOSED",
        "reason": "가격을 바꿨습니다",
        "conditions": None,
        "citations": ["000000030AJJM"],
    }
    change: dict[str, Any] = {
        "proposal": {"id": "000000030AJNM", "revision": 1},
        "target": {"id": "000000030AKHR", "revision": 1, "category": "APPROVED"},
        "status": None,
        "assignee": None,
        "due": {"value": None},
        "reason": "기한을 비웠습니다",
        "citations": [],
    }
    return {"ok": True, "relations": [relation], "task_changes": [change], "dropped": []}


def _summary_row() -> dict[str, Any]:
    source = {
        "item": {"id": "0000000HQGPK0", "revision": 1, "category": "APPROVED"},
        "evidence": ["0000000HQGPK1"],
    }
    statement = {
        "section": "CONCEPTS",
        "title": "멱등 키",
        "explanation": "중복 청구를 막습니다.",
        "sources": [source],
    }
    body = {
        "statements": [statement, statement],
        "criteria": "현재 승인본",
        "unavailable_reason": None,
    }
    return {"ok": True, "summary": body}


def test_관계와_할_일_변경마다_판정_단위가_하나다() -> None:
    assert len(project_relation_subjects(_relation_row(), PRICE)) == 2


def test_관계_근거를_전사_줄_번호로_보여_준다() -> None:
    assert "근거 줄: [4]" in project_relation_subjects(_relation_row(), PRICE)[0].output


def test_요약_문장마다_판정_단위가_하나다() -> None:
    assert len(project_summary_subjects(_summary_row(), KINDS)) == 2


def test_요약_문장은_출처_항목_내용을_보여_준다() -> None:
    assert "멱등 키를 사용해야" in project_summary_subjects(_summary_row(), KINDS)[0].output


def test_요약이_없는_줄은_판정_단위가_없다() -> None:
    row = {"ok": False, "error": "NEW_SOURCE_REQUIRED", "failure": {"code": "NEW_SOURCE_REQUIRED"}}
    assert project_summary_subjects(row, KINDS) == ()
