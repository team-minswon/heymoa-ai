from typing import Any

import pytest
from pydantic import ValidationError
from tests.unit.presentation.meeting_analysis.test_schemas import payload

from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    ContextAddition,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_references import label_of, resolve_label
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.infrastructure.persistence.meeting_archive import archive_region
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest

__all__ = ["payload"]


@pytest.fixture
def reviewed_payload(payload: dict[str, Any]) -> dict[str, Any]:
    source = payload["inputs"]["proposals"][0]
    payload["inputs"]["reviewSnapshot"] = {
        "id": "0000000000900",
        "revision": 2,
        "items": [
            {
                "reference": {
                    "type": "REVIEW",
                    "itemId": source["reference"]["proposalId"],
                    "revision": 3,
                },
                "kind": source["kind"],
                "content": "사람이 추가한 내용",
                "included": True,
                "citations": source["citations"],
                "originalProposalRef": None,
            }
        ],
    }
    return payload


def test_검토_입력부터_보관_결과까지_원본_ID로_위장하지_않습니다(
    reviewed_payload: dict[str, Any],
) -> None:
    wire = CreateMeetingAnalysisRequest.model_validate(reviewed_payload)
    request = wire.to_request(CallbackTarget(str(wire.callback_url), None))
    inputs = request.inputs
    reference = resolve_label(inputs, label_of(inputs, inputs.analysis_items[0].reference))
    assert isinstance(reference, ReviewReference)
    outcome = RegionSuccess(
        Tsid(901),
        RelationResult((ContextAddition(reference, "설명", (), RelationJudgment.UNCERTAIN),), ()),
    )
    archived = archive_region(AnalysisRegion.RELATIONS, outcome)
    restored = parse_archived_result(archived).model_dump(mode="json")
    assert (
        restored["contexts"][0]["proposal"]
        == reviewed_payload["inputs"]["reviewSnapshot"]["items"][0]["reference"]
    )


@pytest.mark.parametrize("kind", ["APPROVED", "PROPOSAL", "UNKNOWN"])
def test_회의_검토본에_다른_종류의_항목은_접수하지_않습니다(
    reviewed_payload: dict[str, Any], kind: str
) -> None:
    reviewed_payload["inputs"]["reviewSnapshot"]["items"][0]["reference"]["type"] = kind
    with pytest.raises(ValidationError):
        CreateMeetingAnalysisRequest.model_validate(reviewed_payload)


def test_검토본_생략과_null은_동일한_기존_요청입니다(payload: dict[str, Any]) -> None:
    absent = CreateMeetingAnalysisRequest.model_validate(payload)
    payload["inputs"]["reviewSnapshot"] = None
    explicit = CreateMeetingAnalysisRequest.model_validate(payload)
    callback = CallbackTarget(str(absent.callback_url), None)
    assert absent.to_request(callback) == explicit.to_request(callback)
