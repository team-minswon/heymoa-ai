import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.policies.callback import CallbackTarget
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest


@pytest.fixture
def payload() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[3] / "fixtures/meeting_analysis/request.json"
    value: dict[str, Any] = json.loads(path.read_text())
    return value


def test_원본과_출처를_버리지_않고_안쪽_입력으로_옮깁니다(payload: Any) -> None:
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    assert request.inputs.proposals[1].reference.revision == 2
    assert request.inputs.speakers[0].name is None
    assert request.requested == {AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}
    read = payload["inputs"]["read"]
    for name in ("transcriptRevision", "speakerRevision", "speakerSourceRevision"):
        del read[name]
    del read["complete"], read["consistent"]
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
        del payload["inputs"]["read"]["meetingEnded"]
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


def test_schemaVersion_이_없는_옛_요청은_read_의_옛_칸을_떼고_읽습니다(payload: Any) -> None:
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    assert "transcriptRevision" not in wire.model_dump(mode="json")["inputs"]["read"]


def test_schemaVersion_2_요청은_read_의_옛_칸을_받지_않습니다(payload: Any) -> None:
    payload["schemaVersion"] = 2
    with pytest.raises(ValueError, match="transcriptRevision"):
        CreateMeetingAnalysisRequest.model_validate(payload)


def test_schemaVersion_2_요청은_옛_칸_없이_읽습니다(payload: Any) -> None:
    payload["schemaVersion"] = 2
    for name in ("transcriptRevision", "speakerRevision", "speakerSourceRevision"):
        del payload["inputs"]["read"][name]
    del payload["inputs"]["read"]["complete"]
    del payload["inputs"]["read"]["consistent"]
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    assert wire.model_dump(mode="json", exclude_unset=True) == payload


def test_준비_미완료와_정상_빈_회의를_문법_오류로_바꾸지_않습니다(payload: Any) -> None:
    payload["inputs"].update(proposals=[], utterances=[], speakers=[])
    payload["inputs"]["read"].update(boundarySequence=0, applies=[], meetingEnded=False)
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    assert request.inputs.utterances == () and not request.inputs.read.meeting_ended


@pytest.mark.parametrize("targets", [None, [], ["000000000000Z"]])
def test_실제_화자_처리_목록의_null과_빈_대상을_구분합니다(payload: Any, targets: Any) -> None:
    payload["inputs"]["read"]["speakerSourceSegmentIds"] = targets
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    actual = request.inputs.read.speaker_source_segment_ids
    assert (None if actual is None else [str(item) for item in actual]) == targets


def test_요약만_요청해도_접수합니다(payload: Any) -> None:
    wire = CreateMeetingAnalysisRequest.model_validate({**payload, "requestedRegions": ["SUMMARY"]})
    assert wire.to_request(CallbackTarget(str(wire.callback_url), None)).requested == frozenset(
        {AnalysisRegion.SUMMARY}
    )


def test_지난_안건의_바로_앞_참조를_읽습니다(payload: Any) -> None:
    from heymoa.application.dto.meeting_analysis.meeting_links import PriorAgendaLinkDto
    from heymoa.application.identifiers.tsid import Tsid

    payload["inputs"]["priorNotes"] = [
        {
            "noteId": "0000000000070",
            "startedAt": "2026-09-10T00:00:00Z",
            "speakers": [],
            "proposals": [],
            "agendas": [
                {
                    "agendaId": "0000000000071",
                    "title": "앞선 안건",
                    "completed": False,
                    "proposalIds": [],
                    "description": [],
                    "conclusions": [],
                    "openItems": [],
                    "previous": {"noteId": "0000000000060", "agendaId": "0000000000061"},
                }
            ],
        }
    ]
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    inputs = wire.to_request(CallbackTarget(str(wire.callback_url), None)).inputs

    assert inputs.prior_notes[0].agendas[0].previous == PriorAgendaLinkDto(
        Tsid.from_string("0000000000060"), Tsid.from_string("0000000000061")
    )


def test_큐로_되물은_본문은_callback_출처까지_검사합니다(payload: Any) -> None:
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


def test_schemaVersion_이_null_인_요청도_옛_요청이라_read_의_옛_칸을_떼고_읽습니다(
    payload: Any,
) -> None:
    payload["schemaVersion"] = None
    wire = CreateMeetingAnalysisRequest.model_validate(payload)
    assert "transcriptRevision" not in wire.model_dump(mode="json")["inputs"]["read"]
