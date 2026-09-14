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
