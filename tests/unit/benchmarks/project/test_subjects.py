"""프로젝트 관계 자리의 기록 한 줄을 판정 단위로 푸는지 봅니다."""

from typing import Any

from benchmarks.project.cases import read_relation_case
from benchmarks.project.subjects import project_relation_subjects
from tests.paths import DATASETS

PRICE = read_relation_case(
    DATASETS
    / "samples"
    / "synthetic-meeting-project-relation-cases-26"
    / "01-orbit-price-replaces.json"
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


def test_관계와_할_일_변경마다_판정_단위가_하나다() -> None:
    assert len(project_relation_subjects(_relation_row(), PRICE)) == 2


def test_관계_근거를_전사_줄_번호로_보여_준다() -> None:
    assert "근거 줄: [4]" in project_relation_subjects(_relation_row(), PRICE)[0].output
