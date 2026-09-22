import pytest
from pydantic import ValidationError
from tests.unit.application.project_analysis import test_values as values

from heymoa.application.dto.project_analysis.input import ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import ApprovedSource
from heymoa.infrastructure.agent.analysis.project_summary_output import SummaryOutput

snapshot = values.snapshot


def test_요약의_승인_출처는_실제_항목과_근거로_복원됩니다(snapshot: ProjectSnapshot) -> None:
    output = SummaryOutput.model_validate(
        {
            "statements": [
                {
                    "section": "DIRECTION",
                    "title": "현재 방향",
                    "explanation": "원본 기준 설명",
                    "sources": [{"type": "APPROVED", "number": 1, "revision": 1, "evidence": [1]}],
                }
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )
    assert output.to_result(snapshot).statements[0].sources == (
        ApprovedSource(snapshot.items[0].reference, snapshot.items[0].evidence),
    )


def test_구조화_출력은_중첩_객체의_모든_필드를_요구합니다() -> None:
    schema = SummaryOutput.model_json_schema()
    objects = [
        value
        for value in [schema, *schema.get("$defs", {}).values()]
        if value.get("type") == "object"
    ]
    assert all(
        value["additionalProperties"] is False
        and set(value["required"]) == set(value["properties"])
        for value in objects
    )


def _approved(evidence: list[int]) -> dict[str, object]:
    return {
        "statements": [
            {
                "section": "DIRECTION",
                "title": "현재 방향",
                "explanation": "원본 기준 설명",
                "sources": [{"type": "APPROVED", "number": 1, "revision": 1, "evidence": evidence}],
            }
        ],
        "criteria": "원본",
        "unavailable_reason": None,
    }


def test_같은_근거를_두_번_쓴_것은_접고_요약을_버리지_않습니다(snapshot: ProjectSnapshot) -> None:
    """모델이 같은 근거를 두 번 적는 것은 정보 손실이 아닙니다. 그걸로 요약 전체를 버리면
    사용자는 만들어진 설명을 못 봅니다 (APP-683)."""
    output = SummaryOutput.model_validate(_approved([1, 1]))

    source = output.to_result(snapshot).statements[0].sources[0]

    assert isinstance(source, ApprovedSource)
    assert source.evidence == snapshot.items[0].evidence


def test_빈_근거는_형식_단계에서_막힙니다() -> None:
    """도메인까지 가기 전에 거절합니다. provider 도 같은 `minItems` 를 보므로 모델이 애초에
    빈 배열을 못 만듭니다 (APP-683)."""
    with pytest.raises(ValidationError, match="at least 1 item"):
        SummaryOutput.model_validate(_approved([]))


def test_빈_배열을_스키마가_막습니다() -> None:
    """도메인이 거절할 것을 형식 단계에서 막습니다. provider 가 `minItems` 를 보면 모델이
    애초에 빈 배열을 못 만듭니다 (APP-683)."""
    defs = SummaryOutput.model_json_schema()["$defs"]

    assert defs["ApprovedOutput"]["properties"]["evidence"]["minItems"] == 1
    assert defs["StatementOutput"]["properties"]["sources"]["minItems"] == 1
