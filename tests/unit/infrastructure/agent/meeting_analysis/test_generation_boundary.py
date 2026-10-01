from dataclasses import replace
from typing import Any

import pytest
from tests.doubles.ports import EmptyProjects
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import (
    Model,
    build,
    relations,
)

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionSuccess,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_generation import MeetingGeneration
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration


class Ready:
    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
        return None


def _job(inputs: MeetingInput) -> MeetingAnalysisJob:
    return MeetingAnalysisJob(
        Tsid(400),
        Tsid(401),
        inputs,
        "input-1",
        frozenset({AnalysisRegion.RELATIONS}),
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReader(Tsid(1), Tsid(2)),
    )


def _progress_to(target: str) -> dict[str, Any]:
    """현황 S1 이 `target` 의 진행을 보고한다는 reports_progress 항목입니다."""
    return {
        "status_report": "S1",
        "target": target,
        "judgment": "PROPOSED",
        "reason": "적용은 보고됐지만 효과는 미확인입니다.",
        "citations": [6],
    }


def _broken(inputs: MeetingInput, failure: str) -> tuple[MeetingInput, dict[str, Any]]:
    """결정 D1 이 안건 A1 에 속한다는 항목에서 하나씩 어긋납니다.

    종류 오류는 현황 S1 의 진행 대상에 질문 Q1 을 적는 것으로 만듭니다.
    """
    item: dict[str, Any] = {
        "member": "D1",
        "agenda": "A1",
        "judgment": "PROPOSED",
        "reason": "캐시 도입 결정은 조회 성능 안건에 속합니다.",
        "citations": [5],
    }
    if failure == "retracted_agenda":
        proposals = list(inputs.proposals)
        proposals[7] = replace(
            proposals[7], status=ProposalStatus.CLOSED, close_reason=CloseReason.RETRACTED
        )
        inputs = replace(inputs, proposals=tuple(proposals))
    elif failure == "missing_agenda":
        item["agenda"] = "A99"
    elif failure == "no_evidence":
        item["citations"] = []
    elif failure == "wrong_target_kind":
        return inputs, {"reports_progress": [_progress_to("Q1")]}
    else:
        item["member"] = "D2"
    return inputs, {"belongs_to": [item]}


async def _outcomes(inputs: MeetingInput, output: dict[str, Any]) -> list[Any]:
    generator = build(Model(output, replies={"AssignmentOutput": {"assignments": []}}))
    return [
        outcome
        async for _, outcome in LangGraphMeetingGeneration(
            MeetingGeneration(
                Ready(),
                generator,
                result_version_factory=lambda: Tsid(500),
                projects=EmptyProjects(),
                assignment_window=3,
            )
        ).generate(_job(inputs))
    ]


async def test_스키마로_읽히지_않는_출력만_영역_실패입니다(
    structured_meeting: MeetingInput,
) -> None:
    """종류별 목록이 하나 빠진 출력은 계약 위반이라 영역이 INVALID_OUTPUT 으로 끝납니다."""
    output = relations()
    del output["executes"]
    assert await _outcomes(structured_meeting, output) == [
        RegionFailure("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")
    ]


@pytest.mark.parametrize(
    "failure",
    ["missing_agenda", "no_evidence", "retracted_agenda", "wrong_target_kind", "retracted"],
)
async def test_관계_하나의_오류는_그_관계만_버리고_영역은_성공합니다(
    structured_meeting: MeetingInput, failure: str
) -> None:
    """표 밖 라벨·근거 없음·철회 끝점·칸의 종류 오류는 그 관계만 빠지고 영역은 성공합니다.
    관계 하나 때문에 회의를 잃지 않습니다."""
    inputs, groups = _broken(structured_meeting, failure)
    outcome = (await _outcomes(inputs, relations(**groups)))[0]
    assert isinstance(outcome, RegionSuccess)
    assert isinstance(outcome.result, RelationResult) and outcome.result.relations == ()


async def test_어댑터는_라벨을_옮길_뿐_해석하지_않습니다(structured_meeting: MeetingInput) -> None:
    """칸에 정의 밖 종류가 와도 어댑터는 초안으로 옮깁니다. 판정은 application 몫입니다."""
    generator = build(Model(relations(reports_progress=[_progress_to("Q1")])))
    result = await generator.generate_region(
        structured_meeting, AnalysisRegion.RELATIONS, Tsid(401)
    )
    assert isinstance(result, RelationDrafts) and (
        result.relations[0].kind.value,
        result.relations[0].source,
        result.relations[0].target,
    ) == ("REPORTS_PROGRESS", "S1", "Q1")
