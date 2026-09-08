from dataclasses import replace

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build, link

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_generation import MeetingGeneration
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus


class Ready:
    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
        return None


@pytest.mark.parametrize(
    "failure",
    ["retracted_agenda", "missing_agenda", "no_evidence", "reversed", "direction", "retracted"],
)
async def test_모델_출력의_관계_판정은_application에서_실패로_구분합니다(
    structured_meeting: MeetingInput, failure: str
) -> None:
    inputs = structured_meeting
    item = {
        **link(),
        "kind": "BELONGS_TO",
        "target": {"number": 8, "revision": 1},
        "citations": [5],
    }
    if failure == "retracted_agenda":
        proposals = list(inputs.proposals)
        proposals[7] = replace(
            proposals[7], status=ProposalStatus.CLOSED, close_reason=CloseReason.RETRACTED
        )
        inputs = replace(inputs, proposals=tuple(proposals))
    elif failure == "missing_agenda":
        item["target"]["number"] = 99
    elif failure == "no_evidence":
        item["citations"] = []
    elif failure == "reversed":
        item["source"], item["target"] = item["target"], item["source"]
    elif failure == "direction":
        item = {**link(), "kind": "BACKGROUND"}
    else:
        item["source"]["number"] = 5
    generator = build(Model({"contexts": [], "relations": [item]}))
    job = MeetingAnalysisJob(
        Tsid(400),
        Tsid(401),
        inputs,
        "input-1",
        frozenset({AnalysisRegion.RELATIONS}),
        CallbackTarget("https://server.test/callback", None),
    )
    results = [
        outcome
        async for _, outcome in MeetingGeneration(
            Ready(), generator, result_version_factory=lambda: Tsid(500)
        ).generate(job)
    ]
    assert results == [RegionFailure("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")]


async def test_어댑터는_명제_종류별_수용_판정을_하지_않습니다(
    structured_meeting: MeetingInput,
) -> None:
    generator = build(Model({"contexts": [], "relations": [{**link(), "kind": "BACKGROUND"}]}))
    result = await generator.generate_region(
        structured_meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert isinstance(result, RelationResult) and result.relations[0].kind.value == "BACKGROUND"
