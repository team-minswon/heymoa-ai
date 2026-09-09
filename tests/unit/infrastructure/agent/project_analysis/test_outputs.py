from typing import Any

import pytest
from pydantic import BaseModel, ValidationError
from tests.unit.application.project_analysis import test_references as references

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import ApprovedSource
from heymoa.infrastructure.agent.analysis.project_output import ComparisonOutput
from heymoa.infrastructure.agent.analysis.project_summary_output import SummaryOutput

meeting = references.meeting
snapshot = references.snapshot
inputs = references.inputs


def payload() -> dict[str, Any]:
    return {
        "relations": [],
        "additions": [],
        "limitations": [],
        "unresolved": [],
        "updates": [
            {
                "target": {"number": 2, "revision": 2},
                "support": [{"item": {"number": 2, "revision": 1}, "citations": [1]}],
                "content": {"value": "검토할 최종 내용"},
                "current": None,
                "task_status": None,
                "assignee": {"value": None},
                "due": None,
            }
        ],
    }


def test_모델_번호를_서로_다른_참조로_복원하고_미변경과_해제를_구분합니다(
    inputs: ProjectInput,
) -> None:
    result = ComparisonOutput.model_validate(payload()).to_result(inputs)
    update = result.updates[0]
    assert (
        update.target.category,
        update.support[0].item.category,
        update.assignee.value if update.assignee else "absent",
        update.due,
        update.content.value if update.content else None,
    ) == ("APPROVED", "REVIEW", None, None, "검토할 최종 내용")


@pytest.mark.parametrize("invalid", ["missing", "boolean", "content-null"])
def test_모델_출력의_누락과_잘못된_값을_정상_효과로_읽지_않습니다(invalid: str) -> None:
    data = payload()
    if invalid == "missing":
        del data["updates"][0]["content"]
    elif invalid == "boolean":
        data["updates"][0]["target"]["number"] = True
    else:
        data["updates"][0]["content"]["value"] = None
    with pytest.raises(ValidationError):
        ComparisonOutput.model_validate(data)


def test_과거_승인_revision을_복원하지_않습니다(inputs: ProjectInput) -> None:
    data = payload()
    data["updates"][0]["target"]["revision"] = 1
    with pytest.raises(ValueError, match="revision"):
        ComparisonOutput.model_validate(data).to_result(inputs)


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


@pytest.mark.parametrize("model", [ComparisonOutput, SummaryOutput])
def test_구조화_출력은_중첩_객체의_모든_필드를_요구합니다(model: type[BaseModel]) -> None:
    schema = model.model_json_schema()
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
