import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from heymoa.presentation.schemas.chat import AgentChatMessageRequest, ResolveToolApprovalRequest
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest


@pytest.fixture
def meeting_body() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[2] / "fixtures/meeting_analysis/request.json"
    value: dict[str, Any] = json.loads(path.read_text())
    return value


@pytest.mark.parametrize("model", [AgentChatMessageRequest, ResolveToolApprovalRequest])
@pytest.mark.parametrize("fields, expected", [({}, Language.KO), ({"language": "en"}, Language.EN)])
def test_채팅_시작과_재개의_언어를_턴으로_옮깁니다(
    model: type[AgentChatMessageRequest], fields: dict[str, str], expected: Language
) -> None:
    body = {"message": "Please summarize", "workspaceId": "ws", "turnId": "turn", **fields}
    if model is ResolveToolApprovalRequest:
        body["decision"] = "APPROVED"
    assert model.model_validate(body).to_turn("chat").language is expected


@pytest.mark.parametrize("model", [AgentChatMessageRequest, ResolveToolApprovalRequest])
@pytest.mark.parametrize("language", ["fr", "EN", "", None])
def test_채팅은_지원하지_않는_언어를_거절합니다(
    model: type[AgentChatMessageRequest], language: str | None
) -> None:
    body = {
        "message": "Please summarize",
        "workspaceId": "ws",
        "turnId": "turn",
        "language": language,
    }
    if model is ResolveToolApprovalRequest:
        body["decision"] = "APPROVED"
    with pytest.raises(ValidationError, match="language"):
        model.model_validate(body)


@pytest.mark.parametrize("fields, expected", [({}, Language.KO), ({"language": "en"}, Language.EN)])
def test_회의_언어를_실행_요청으로_옮깁니다(
    meeting_body: dict[str, Any], fields: dict[str, str], expected: Language
) -> None:
    wire = CreateMeetingAnalysisRequest.model_validate({**meeting_body, **fields})
    assert wire.to_request(CallbackTarget(str(wire.callback_url), None)).language is expected


@pytest.mark.parametrize("language", ["fr", "EN", "", None])
def test_회의는_지원하지_않는_언어를_거절합니다(
    meeting_body: dict[str, Any], language: str | None
) -> None:
    with pytest.raises(ValidationError, match="language"):
        CreateMeetingAnalysisRequest.model_validate({**meeting_body, "language": language})


def test_회의_언어는_기존_입력_버전을_바꾸지_않습니다(meeting_body: dict[str, Any]) -> None:
    ko = CreateMeetingAnalysisRequest.model_validate(meeting_body)
    en = CreateMeetingAnalysisRequest.model_validate({**meeting_body, "language": "en"})
    assert input_version(ko.inputs.to_input()) == input_version(en.inputs.to_input())
