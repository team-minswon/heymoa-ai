from typing import Any

from tests.doubles.ports import EmptyAgendas, EmptyProjects
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionSuccessDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.relation_refinement_graph import LangGraphRelationRefiner
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
from heymoa.infrastructure.policies.loading import load_policies


class Ready:
    async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
        return None


def _job(inputs: MeetingInputDto) -> MeetingAnalysisJobDto:
    return MeetingAnalysisJobDto(
        Tsid(400),
        Tsid(401),
        inputs,
        "input-1",
        frozenset({AnalysisRegion.RELATIONS}),
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


async def _outcomes(inputs: MeetingInputDto, output: dict[str, Any]) -> list[Any]:
    generator = build(Model(output, replies={"AssignmentOutput": {"assignments": []}}))
    policies = load_policies()
    return [
        outcome
        async for _, outcome in LangGraphMeetingGeneration(
            MeetingGenerationService(
                Ready(),
                generator,
                result_version_factory=lambda: Tsid(500),
                relations=LangGraphRelationsDrafts(
                    generator,
                    LangGraphRelationRefiner(
                        generator, policies.relations, policies.meeting_analysis.relation_refinement
                    ),
                    EmptyProjects(),
                    3,
                ),
                agendas=AgendaRoute(EmptyAgendas(), False, lambda _run, _summary: None),
            )
        ).generate(_job(inputs))
    ]


async def test_다듬기_호출이_스키마로_읽히지_않아도_영역은_성공하고_최악은_초안입니다(
    structured_meeting: MeetingInputDto,
) -> None:
    """초안이 없는 회의라 최악은 관계 없음입니다. 호출 하나 때문에 회의를 잃지 않습니다."""
    outcome = (await _outcomes(structured_meeting, {"parents": "깨짐"}))[0]
    assert isinstance(outcome, RegionSuccessDto) and outcome.result.relations == ()


async def test_정의_밖_부모_판정만_버리고_영역은_성공합니다(
    structured_meeting: MeetingInputDto,
) -> None:
    """모든 호출에 같은 판정이 와도 자식·부모 자리나 끝점이 맞지 않는 것은 버립니다."""
    wrong = {
        "child": "P1",
        "parent": "P1",
        "kind": "IMPLEMENTS",
        "judgment": "PROPOSED",
        "reason": "자기 자신을 부모로 적었습니다.",
        "citations": [1],
    }
    outcome = (await _outcomes(structured_meeting, {"parents": [wrong], "challenges": []}))[0]
    assert isinstance(outcome, RegionSuccessDto) and outcome.result.relations == ()
