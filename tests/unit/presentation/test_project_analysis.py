from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.dto.assignee import SpeakerLabelAssigneeDto
from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget, TrustedOrigins
from heymoa.presentation.schemas.project_analysis import (
    CreateProjectAnalysisRequest,
    project_analysis_request,
)

TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다
ORIGINS = TrustedOrigins.of(("https://server.test",), TOKEN)


@pytest.fixture
def payload() -> dict[str, Any]:
    return {
        "requestId": "000000000001J",
        "purpose": "CONCEPT_SUMMARY",
        "callbackUrl": "https://server.test/internal/v1/callbacks/project-analyses/000000000001J",
        "inputs": {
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


def test_이전_실행_식별자는_받지_않습니다(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CreateProjectAnalysisRequest.model_validate({**payload, "previousRunId": None})


def test_설명만_있는_프로젝트의_요약_접수를_변환합니다(payload: dict[str, Any]) -> None:
    model = CreateProjectAnalysisRequest.model_validate(payload)
    request = model.to_request(CallbackTarget(str(model.callback_url), None))
    assert request.purpose is ProjectPurpose.CONCEPT_SUMMARY
    assert request.inputs.project.description_revision == 2


@pytest.mark.parametrize("invalid", ["boolean", "missing", "negative", "tsid", "purpose"])
def test_원본_버전과_목적의_잘못된_형식을_거절합니다(payload: dict[str, Any], invalid: str) -> None:
    project = payload["inputs"]["project"]
    if invalid == "boolean":
        project["approvalVersion"] = True
    elif invalid == "negative":
        project["descriptionRevision"] = -1
    elif invalid == "missing":
        del project["approvalVersion"]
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


def test_승인항목의_원본_참조와_구조화한_담당_기한을_옮깁니다(payload: dict[str, Any]) -> None:
    project = payload["inputs"]["project"]
    project["items"] = [
        {
            "reference": {"type": "APPROVED", "itemId": "0000000000001", "revision": 2},
            "kind": "ACTION_ITEM",
            "content": "작업 내용",
            "current": True,
            "taskStatus": "OPEN",
            "assignee": {"type": "SPEAKER_LABEL", "noteId": "0000000000009", "label": "S1"},
            "due": "2026-09-20",
            "evidence": [],
        }
    ]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    request = model.to_request(CallbackTarget(str(model.callback_url), None))
    item = request.inputs.project.items[0]
    assert (item.reference.category, item.assignee, item.due) == (
        "APPROVED",
        SpeakerLabelAssigneeDto(Tsid(9), "S1"),
        date(2026, 9, 20),
    )


def _action_item(**fields: object) -> dict[str, Any]:
    return {
        "reference": {"type": "APPROVED", "itemId": "0000000000001", "revision": 2},
        "kind": "ACTION_ITEM",
        "content": "작업 내용",
        "current": True,
        "taskStatus": "OPEN",
        "evidence": [],
        **fields,
    }


def test_담당_기한_키가_빠진_할_일은_미확인으로_받습니다(payload: dict[str, Any]) -> None:
    payload["inputs"]["project"]["items"] = [_action_item()]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    item = model.to_request(CallbackTarget(str(model.callback_url), None)).inputs.project.items[0]
    assert (item.assignee, item.due) == (None, None)


@pytest.mark.parametrize(
    "fields",
    [
        {"assignee": {"type": "USER", "id": "0000000000009", "name": " "}},
        {"due": "다음 회의까지"},
    ],
    ids=["blank-name", "due-text"],
)
def test_공백_이름_담당이나_날짜가_아닌_기한은_접수하지_않습니다(
    payload: dict[str, Any], fields: dict[str, object]
) -> None:
    """공백 이름은 스키마를 지나 값 변환에서 거절되고, 라우터가 둘 다 요청 오류로 돌려줍니다."""
    payload["inputs"]["project"]["items"] = [_action_item(**fields)]
    with pytest.raises(ValueError):
        model = CreateProjectAnalysisRequest.model_validate(payload)
        model.to_request(CallbackTarget(str(model.callback_url), None))


def _with_relation(
    payload: dict[str, Any], conditions: str | None, reason: str | None
) -> ProjectInputDto:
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
            "assignee": None,
            "due": None,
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
            "reason": reason,
            "conditions": conditions,
            "evidence": [],
        }
    ]
    model = CreateProjectAnalysisRequest.model_validate(payload)
    return model.to_request(CallbackTarget(str(model.callback_url), None)).inputs


@pytest.mark.parametrize("conditions", [None, "비용 검토를 완료한 경우"])
def test_승인_관계의_조건을_원문_그대로_받습니다(
    payload: dict[str, Any], conditions: str | None
) -> None:
    inputs = _with_relation(payload, conditions, "승인 이유")
    assert inputs.project.relations[0].conditions == conditions


def test_회의_원장에서_확정된_설명_없는_승인_관계를_받습니다(payload: dict[str, Any]) -> None:
    inputs = _with_relation(payload, None, None)
    assert inputs.project.relations[0].reason is None


def test_되물은_본문은_신뢰하는_출처의_callback_이면_토큰을_실어_요청으로_읽습니다(
    payload: dict[str, Any],
) -> None:
    request = project_analysis_request(payload, ORIGINS)

    assert request.purpose is ProjectPurpose.CONCEPT_SUMMARY
    assert request.callback.url == payload["callbackUrl"] and request.callback.token == TOKEN


@pytest.mark.parametrize("invalid", ["origin", "path", "purpose", "source"])
def test_되물은_본문이_틀리면_ValueError_입니다(payload: dict[str, Any], invalid: str) -> None:
    """큐 경로에는 400 응답이 없습니다. 올려서 메시지를 남기고 DLQ 로 보냅니다."""
    if invalid == "origin":
        payload["callbackUrl"] = payload["callbackUrl"].replace("server.test", "untrusted.test")
    elif invalid == "path":
        payload["callbackUrl"] += "/other"
    elif invalid == "purpose":
        payload["purpose"] = "COMPARISON"
    else:
        payload["inputs"]["project"]["approvalVersion"] = True

    with pytest.raises(ValueError):  # noqa: PT011
        project_analysis_request(payload, ORIGINS)
