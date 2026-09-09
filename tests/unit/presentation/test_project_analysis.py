import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.policies.callback import CallbackTarget
from heymoa.presentation.schemas.project_analysis import CreateProjectAnalysisRequest


@pytest.fixture
def payload() -> dict[str, Any]:
    return {
        "requestId": "000000000001J",
        "previousRunId": None,
        "purpose": "CONCEPT_SUMMARY",
        "callbackUrl": "https://server.test/internal/v1/callbacks/project-analyses/000000000001J",
        "inputs": {
            "meeting": None,
            "project": {
                "projectId": "0000000000007",
                "description": "프로젝트 원본 설명",
                "descriptionRevision": 2,
                "approvalVersion": 3,
                "complete": True,
                "consistent": True,
                "items": [],
                "relations": [],
                "evidence": [],
            },
        },
    }


def test_설명만_있는_프로젝트의_요약_접수를_변환합니다(payload: dict[str, Any]) -> None:
    model = CreateProjectAnalysisRequest.model_validate(payload)
    request = model.to_request(CallbackTarget(str(model.callback_url), None))
    assert request.purpose is ProjectPurpose.CONCEPT_SUMMARY and request.inputs.meeting is None
    assert request.inputs.project.description_revision == 2


@pytest.mark.parametrize("invalid", ["boolean", "missing", "negative", "tsid", "purpose"])
def test_원본_버전과_목적의_잘못된_형식을_거절합니다(payload: dict[str, Any], invalid: str) -> None:
    project = payload["inputs"]["project"]
    if invalid == "boolean":
        project["approvalVersion"] = True
    elif invalid == "negative":
        project["descriptionRevision"] = -1
    elif invalid == "missing":
        del project["consistent"]
    elif invalid == "tsid":
        project["projectId"] = "ZZZZZZZZZZZZZ"
    else:
        payload["purpose"] = "COMPARISON"
    with pytest.raises(ValidationError):
        CreateProjectAnalysisRequest.model_validate(payload)


@pytest.mark.parametrize("suffix", ["?query=x", "#fragment", "/other"])
def test_callback_경로를_바꾸지_못합니다(payload: dict[str, Any], suffix: str) -> None:
    payload["callbackUrl"] += suffix
    with pytest.raises(ValidationError):
        CreateProjectAnalysisRequest.model_validate(payload)


def test_callback_사용자_정보를_허용하지_않습니다(payload: dict[str, Any]) -> None:
    payload["callbackUrl"] = payload["callbackUrl"].replace("server.test", "user@server.test")
    with pytest.raises(ValidationError):
        CreateProjectAnalysisRequest.model_validate(payload)


def test_비교는_실제_원본과_검토본을_함께_요구합니다(payload: dict[str, Any]) -> None:
    meeting = json.loads((Path("tests/fixtures/meeting_analysis/request.json")).read_text())[
        "inputs"
    ]
    payload["purpose"] = "COMPARISON"
    payload["inputs"]["meeting"] = meeting
    payload["inputs"]["project"]["projectId"] = meeting["projectId"]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    with pytest.raises(ValueError, match="검토본"):
        model.to_request(CallbackTarget(str(model.callback_url), None))


def test_승인항목의_원본_참조와_담당_기한_원문을_보존합니다(payload: dict[str, Any]) -> None:
    project = payload["inputs"]["project"]
    project["items"] = [
        {
            "reference": {"type": "APPROVED", "itemId": "0000000000001", "revision": 2},
            "kind": "ACTION_ITEM",
            "content": "작업 내용",
            "current": True,
            "taskStatus": "OPEN",
            "assigneeText": "민수",
            "dueText": "다음 회의까지",
            "evidence": [],
        }
    ]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    request = model.to_request(CallbackTarget(str(model.callback_url), None))
    item = request.inputs.project.items[0]
    assert (item.reference.category, item.assignee, item.due) == (
        "APPROVED",
        "민수",
        "다음 회의까지",
    )


@pytest.mark.parametrize("conditions", [None, "비용 검토를 완료한 경우"])
def test_승인_관계의_조건을_원문_그대로_받습니다(
    payload: dict[str, Any], conditions: str | None
) -> None:
    project = payload["inputs"]["project"]
    refs = [
        {"type": "APPROVED", "itemId": id_, "revision": 1}
        for id_ in ("0000000000001", "0000000000002")
    ]
    project["items"] = [
        {
            "reference": ref,
            "kind": "DECISION",
            "content": "결정 내용",
            "current": True,
            "taskStatus": None,
            "assigneeText": None,
            "dueText": None,
            "evidence": [],
        }
        for ref in refs
    ]
    project["relations"] = [
        {
            "id": "0000000000003",
            "source": refs[0],
            "target": refs[1],
            "kind": "FUTURE_KIND",
            "label": "승인된 관계",
            "definitionVersion": 7,
            "reason": "승인 이유",
            "conditions": conditions,
            "evidence": [],
        }
    ]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    request = model.to_request(CallbackTarget(str(model.callback_url), None))
    assert request.inputs.project.relations[0].conditions == conditions


@pytest.mark.parametrize("purpose", ["CONCEPT_SUMMARY", "CROSS_PROJECT_LINKS"])
def test_프로젝트_간_연결에만_관련_프로젝트를_요구합니다(
    payload: dict[str, Any], purpose: str
) -> None:
    """관련 프로젝트가 있으면 연결 목적, 없으면 요약 목적입니다. 어긋나면 접수하지 않습니다."""
    other = dict(payload["inputs"]["project"], projectId="0000000000008")
    payload["purpose"] = purpose
    payload["inputs"]["related"] = [other] if purpose == "CONCEPT_SUMMARY" else []
    with pytest.raises(ValidationError):
        CreateProjectAnalysisRequest.model_validate(payload)
    payload["inputs"]["related"] = [] if purpose == "CONCEPT_SUMMARY" else [other]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    request = model.to_request(CallbackTarget(str(model.callback_url), None))
    assert (request.purpose.value, len(request.inputs.related)) == (
        purpose,
        0 if purpose == "CONCEPT_SUMMARY" else 1,
    )
