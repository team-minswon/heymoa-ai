"""설계 문서의 핵심 주장을 golden 으로 검증합니다.

주장: 연산 6종은 파생이고 원시는 `creates` / `updates` 둘이다.

참이면 wire 델타를 정규형으로 분해했다가 되접었을 때 원본과 같아야 합니다. 여기서
`tests/fixtures/live_context/cases.yml` 의 기대 출력 전부가 왕복을 통과합니다. 통과하면
호출을 둘로 가른 뒤에도 `expected` 를 다시 쓸 필요가 없습니다.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.replay.normal_form import ProjectionError, decompose, project

FIXTURE = Path("tests/fixtures/live_context/cases.yml")


def _cases() -> list[dict[str, Any]]:
    raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    return list(raw["cases"])


def _ids() -> list[str]:
    return [case["name"] for case in _cases()]


@pytest.mark.parametrize("case", _cases(), ids=_ids())
def test_golden_기대출력은_정규형_왕복을_통과한다(case: dict[str, Any]) -> None:
    expected = case["expected"]["deltas"]

    assert project(decompose(expected)) == expected


def test_golden에_여섯_operation이_모두_들어_있다() -> None:
    seen = {delta["operation"] for case in _cases() for delta in case["expected"]["deltas"]}

    assert seen == {"CREATE", "AMEND", "CORRECT", "RETRACT", "RESOLVE", "REAFFIRM"}, (
        "왕복 증명이 의미 있으려면 golden 이 여섯 연산을 다 덮어야 한다"
    )


def test_REPLACE는_REFUTES_유무로_CORRECT와_AMEND를_가른다() -> None:
    """`CORRECT` 를 없앴습니다. spec 의 revision 전이표에서 `AMEND` 와 글자 하나 다르지
    않습니다 — 둘 다 `n → n+1`, 새 content, kind·상태 불변, `aiSemanticRevisionCount +1`.

    원장이 구분하지 않는 것을 모델에게 고르게 하면 실패 지점만 하나 늘어납니다.
    """
    correction = [
        {
            "operation": "CORRECT",
            "outputOrdinal": 0,
            "targetCandidateId": "0K9GVJT2C4Q2B",
            "expectedTargetRevision": 9,
            "content": "오류율은 2%다",
            "evidence": [
                {"role": "SUPPORTS", "line": 2, "segmentId": "0K9GVJT2C4Q0A"},
                {"role": "REFUTES", "line": 2, "segmentId": "0K9GVJT2C4Q0A"},
            ],
            "contextAnchors": [],
        }
    ]

    form = decompose(correction)

    assert form.updates[0].mode == "REPLACE"
    assert project(form)[0]["operation"] == "CORRECT", "REFUTES 가 있으면 CORRECT 다"


def test_answers가_질문_닫기를_함의해_RESOLVE로_조립된다() -> None:
    resolve = [
        {
            "operation": "RESOLVE",
            "outputOrdinal": 0,
            "targetCandidateId": "0K9GVJT2C4Q2C",
            "expectedTargetRevision": 4,
            "results": [
                {
                    "resultOrdinal": 0,
                    "resultKind": "STATUS_REPORT",
                    "content": "배포가 완료됐다",
                    "evidence": [{"role": "SUPPORTS", "line": 2, "segmentId": "0K9GVJT2C4Q0A"}],
                    "contextAnchors": [],
                },
                {
                    "resultOrdinal": 1,
                    "resultKind": "ISSUE",
                    "content": "모니터링이 비어 있다",
                    "evidence": [{"role": "SUPPORTS", "line": 2, "segmentId": "0K9GVJT2C4Q0A"}],
                    "contextAnchors": [],
                },
            ],
        }
    ]

    form = decompose(resolve)

    assert not form.updates, "질문 닫기는 별도 레코드가 아니다 — answers 가 함의한다"
    assert len(form.creates) == 2
    assert all(item.answers == "0K9GVJT2C4Q2C" for item in form.creates)
    assert project(form) == resolve


def test_모르는_operation은_거절한다() -> None:
    with pytest.raises(ProjectionError):
        decompose([{"operation": "SUPERSEDE", "outputOrdinal": 0}])
