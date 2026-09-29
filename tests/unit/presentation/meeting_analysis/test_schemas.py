import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion, MeetingRun, MeetingRunStatus
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.presentation.schemas.meeting_analysis import (
    CreateMeetingAnalysisRequest,
    MeetingAnalysisResponse,
)


@pytest.fixture
def payload() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[3] / "fixtures/meeting_analysis/request.json"
    value: dict[str, Any] = json.loads(path.read_text())
    return value


def test_원본과_출처를_버리지_않고_안쪽_입력으로_옮깁니다(payload: Any) -> None:
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    assert request.inputs.read.speaker_source_revision == 1
    assert request.inputs.proposals[1].reference.revision == 2
    assert request.inputs.speakers[0].name is None
    assert request.requested == {AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}
    assert wire.model_dump(mode="json", exclude_unset=True) == payload


@pytest.mark.parametrize(
    "change",
    [
        "runId",
        "inputVersion",
        "retainedResults",
        "previousRunId",
        "reviewSnapshot",
        "duplicate",
        "empty",
        "id",
        "bool_revision",
        "missing_read",
    ],
)
def test_수신자가_만들_값과_잘못된_요청은_거절합니다(payload: Any, change: str) -> None:
    if change in {"runId", "inputVersion", "retainedResults"}:
        payload[change] = "injected"
    elif change == "previousRunId":
        payload[change] = None
    elif change == "reviewSnapshot":
        payload["inputs"][change] = None
    elif change == "duplicate":
        payload["requestedRegions"] = ["RELATIONS", "RELATIONS"]
    elif change == "empty":
        payload["requestedRegions"] = []
    elif change == "id":
        payload["inputs"]["noteId"] = "Z000000000000"
    elif change == "bool_revision":
        payload["inputs"]["proposals"][0]["reference"]["revision"] = True
    else:
        del payload["inputs"]["read"]["speakerSourceRevision"]
    with pytest.raises(ValidationError):
        CreateMeetingAnalysisRequest.model_validate(payload)


@pytest.mark.parametrize("suffix", ["?secret=value", "#fragment", "/", "other"])
def test_callback_경로가_다르면_거절합니다(payload: Any, suffix: str) -> None:
    payload["callbackUrl"] += suffix
    with pytest.raises(ValidationError, match="callback 경로"):
        CreateMeetingAnalysisRequest.model_validate(payload)


@pytest.mark.parametrize("prefix", ["name@", "name:secret@", "@"])
def test_callback_userinfo는_거절합니다(payload: Any, prefix: str) -> None:
    payload["callbackUrl"] = payload["callbackUrl"].replace("https://", f"https://{prefix}")
    with pytest.raises(ValidationError):
        CreateMeetingAnalysisRequest.model_validate(payload)


@pytest.mark.parametrize(
    "change", ["citation", "speaker", "duplicate", "resolved_issue", "empty_text"]
)
def test_원본_참조_오류는_접수용_DTO_변환에서_거절합니다(payload: Any, change: str) -> None:
    inputs = payload["inputs"]
    if change == "citation":
        inputs["proposals"][0]["citations"][0]["segmentId"] = "0000000000999"
    elif change == "speaker":
        inputs["utterances"][0]["speakerId"] = "absent"
    elif change == "duplicate":
        inputs["proposals"].append(inputs["proposals"][0])
    elif change == "resolved_issue":
        inputs["proposals"][0].update(kind="ISSUE", status="CLOSED", closeReason="RESOLVED")
    else:
        inputs["utterances"][0]["text"] = " "
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    with pytest.raises(ValueError):
        wire.to_request(CallbackTarget(str(wire.callback_url), None))


def test_출처_부재는_임의_버전으로_메우지_않습니다(payload: Any) -> None:
    payload["inputs"]["read"]["speakerSourceRevision"] = None
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    assert request.inputs.read.speaker_source_revision is None


def test_준비_미완료와_정상_빈_회의를_문법_오류로_바꾸지_않습니다(payload: Any) -> None:
    payload["inputs"].update(proposals=[], utterances=[], speakers=[])
    payload["inputs"]["read"].update(boundarySequence=0, applies=[], meetingEnded=False)
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    assert request.inputs.utterances == () and not request.inputs.read.meeting_ended


def test_상태_응답은_미완료와_실패를_구별하고_본문을_노출하지_않습니다() -> None:
    run = MeetingRun(
        Tsid(1),
        Tsid(2),
        "input",
        frozenset(AnalysisRegion),
        "https://server.test",
        b"original-private",
        MeetingRunStatus.ACCEPTED,
        None,
        (),
        Tsid(200),
        Tsid(201),
    )
    accepted = MeetingAnalysisResponse.of(run).model_dump(mode="json")
    assert {item["status"] for item in accepted["regions"]} == {"PENDING"}
    running = run.start(Tsid(3)).record_region(
        Tsid(3),
        ArchivedRegion(
            AnalysisRegion.RELATIONS, None, None, RegionFailure("NOT_READY", "준비되지 않았습니다.")
        ),
    )
    body = MeetingAnalysisResponse.of(running).model_dump(mode="json")
    assert body["regions"][0]["status"] == "FAILED"
    assert body["regions"][1]["status"] == "PENDING"
    assert "original-private" not in json.dumps(body)
    unrequested = replace(run, requested=frozenset({AnalysisRegion.RELATIONS}))
    assert len(MeetingAnalysisResponse.of(unrequested).regions) == 1


@pytest.mark.parametrize("targets", [None, [], ["000000000000Z"]])
def test_실제_화자_처리_목록의_null과_빈_대상을_구분합니다(payload: Any, targets: Any) -> None:
    payload["inputs"]["read"]["speakerSourceSegmentIds"] = targets
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    actual = request.inputs.read.speaker_source_segment_ids
    assert (None if actual is None else [str(item) for item in actual]) == targets


def test_요약만_요청하면_거절하고_관계와_함께면_영역_셋을_접수합니다(payload: Any) -> None:
    with pytest.raises(ValidationError, match="관계 영역"):
        CreateMeetingAnalysisRequest.model_validate({**payload, "requestedRegions": ["SUMMARY"]})
    wire = CreateMeetingAnalysisRequest.model_validate(
        {**payload, "requestedRegions": ["RELATIONS", "EVALUATION", "SUMMARY"]}
    )
    assert wire.to_request(CallbackTarget(str(wire.callback_url), None)).requested == frozenset(
        AnalysisRegion
    )


def test_큐로_되물은_본문도_HTTP_접수와_같은_검사로_읽습니다(payload: Any) -> None:
    from heymoa.application.policies.callback import TrustedOrigins
    from heymoa.presentation.schemas.meeting_analysis import meeting_analysis_request

    trusted = TrustedOrigins.of(("https://server.test",), "secret")
    request = meeting_analysis_request(payload, trusted)
    assert request.callback == CallbackTarget(payload["callbackUrl"], "secret")

    elsewhere = TrustedOrigins.of(("https://other.test",), "secret")
    with pytest.raises(ValueError, match="callback"):
        meeting_analysis_request(payload, elsewhere)
    with pytest.raises(ValidationError):
        meeting_analysis_request({**payload, "requestedRegions": []}, trusted)
