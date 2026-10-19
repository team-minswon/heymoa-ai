import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version, snapshot_job
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest


def _payload() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[3] / "fixtures/meeting_analysis/request.json"
    payload: dict[str, Any] = json.loads(path.read_text())
    current = payload["inputs"]["proposals"][1]
    payload["inputs"]["priorNotes"] = [
        {
            "noteId": "0000000000070",
            "startedAt": "2026-09-10T00:00:00Z",
            "speakers": [],
            "agendas": [],
            "proposals": [
                {key: current[key] for key in ("reference", "kind", "content", "status")}
                | {"evidence": []}
            ],
        }
    ]
    return payload


def _proposal(payload: dict[str, Any], scope: str) -> dict[str, Any]:
    inputs = payload["inputs"]
    proposal: dict[str, Any] = (
        inputs["proposals"][1] if scope == "current" else inputs["priorNotes"][0]["proposals"][0]
    )
    return proposal


def _job(payload: dict[str, Any]) -> MeetingAnalysisJobDto:
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    return MeetingAnalysisJobDto(
        request.request_id,
        Tsid(90),
        request.inputs,
        input_version(request.inputs),
        request.requested,
        request.callback,
        request.reader,
    )


@pytest.mark.parametrize("scope", ["current", "prior"])
@pytest.mark.parametrize("status", [None, *TaskStatus])
def test_현재와_이전_명제의_실제_업무_상태를_입력과_보관에서_유지합니다(
    scope: str, status: TaskStatus | None
) -> None:
    payload = _payload()
    _proposal(payload, scope)["taskStatus"] = status
    job = _job(payload)
    proposals = job.inputs.proposals if scope == "current" else job.inputs.prior_notes[0].proposals

    assert proposals[1 if scope == "current" else 0].task_status is status


@pytest.mark.parametrize("scope", ["current", "prior"])
@pytest.mark.parametrize("status", [None, *TaskStatus])
def test_미상_업무_상태는_옛_보관_모양을_유지하고_알려진_상태는_버전에_반영합니다(
    scope: str, status: TaskStatus | None
) -> None:
    payload = _payload()
    before = _job(payload)
    _proposal(payload, scope)["taskStatus"] = status
    after = _job(payload)
    archived = json.loads(snapshot_job(after))["inputs"]
    proposal = (
        archived["proposals"][1]
        if scope == "current"
        else archived["prior_notes"][0]["proposals"][0]
    )

    assert (
        proposal.get("task_status"),
        "task_status" in proposal,
        after.input_version == before.input_version,
    ) == (
        status,
        status is not None,
        status is None,
    )


@pytest.mark.parametrize("scope", ["current", "prior"])
def test_할_일이_아닌_명제에_업무_상태를_붙이면_거절합니다(scope: str) -> None:
    payload = _payload()
    _proposal(payload, scope).update(kind="DECISION", taskStatus="COMPLETED")

    with pytest.raises(ValueError, match="업무 상태는 할 일"):
        _job(payload)


@pytest.mark.parametrize("scope", ["current", "prior"])
def test_정의되지_않은_업무_상태를_거절합니다(scope: str) -> None:
    payload = _payload()
    _proposal(payload, scope)["taskStatus"] = "DONE"

    with pytest.raises(ValidationError):
        _job(payload)
