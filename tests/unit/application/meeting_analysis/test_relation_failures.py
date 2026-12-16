from dataclasses import replace

import pytest
from tests.unit.application.meeting_analysis.test_generation import Generator, _generation
from tests.unit.application.meeting_analysis.test_generation import job as job
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    FailingJudge,
    _with_prior,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_relation_call_results import EmptyJudge
from tests.unit.infrastructure.agent.meeting_analysis.test_within_relation_graph import (
    Judge,
    _meeting,
)

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkCandidateInputDto,
    LinkHypothesisDraftDto,
)
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


def _ready_meeting(base: MeetingInputDto) -> MeetingInputDto:
    inputs = _meeting(base, 4)
    return replace(
        inputs,
        read=replace(
            inputs.read, speaker_source_segment_ids=tuple(u.id for u in inputs.utterances)
        ),
    )


@pytest.mark.parametrize(
    ("judge", "expected"),
    [(FailingJudge, "GENERATION_FAILED"), (EmptyJudge, "OK:0"), (Judge, "OK:3")],
)
async def test_모든_관계_판정_실패를_정상_빈_결과로_보관하지_않습니다(
    job: MeetingAnalysisJobDto, judge: type[FailingJudge], expected: str
) -> None:
    linker = LangGraphMeetingLinker(judge(), Embedder(), POLICY, 4)
    request = replace(
        job, inputs=_ready_meeting(job.inputs), requested=frozenset({AnalysisRegion.RELATIONS})
    )
    outcomes = dict(
        [item async for item in _generation(Generator(), linker=linker).generate(request)]
    )
    outcome = outcomes[AnalysisRegion.RELATIONS]
    if isinstance(outcome, RegionFailureDto):
        actual = outcome.code
    elif isinstance(outcome.result, RelationResultDto):
        actual = f"OK:{len(outcome.result.conflicts + outcome.result.meeting_links)}"
    else:
        raise AssertionError("관계 영역에 다른 종류의 결과가 왔습니다")
    assert actual == expected


async def test_후보만_성공하고_모든_검증이_실패해도_영역_실패입니다(
    job: MeetingAnalysisJobDto,
) -> None:
    class VerifyDown(FailingJudge):
        async def propose_links(
            self, inputs: LinkCandidateInputDto, run_id: Tsid
        ) -> tuple[LinkHypothesisDraftDto, ...]:
            return (LinkHypothesisDraftDto(0, 0, LinkFate.SUCCEEDS, "같은 대상입니다."),)

    source = next(p for p in job.inputs.proposals if p.kind is ProposalKind.DECISION)
    inputs = _with_prior(replace(job.inputs, proposals=(replace(source, resolves=None),)))
    linker = LangGraphMeetingLinker(VerifyDown(), Embedder(), POLICY, 4)
    request = replace(job, inputs=inputs, requested=frozenset({AnalysisRegion.RELATIONS}))
    outcomes = dict(
        [item async for item in _generation(Generator(), linker=linker).generate(request)]
    )

    assert isinstance(outcomes[AnalysisRegion.RELATIONS], RegionFailureDto)


async def test_일부_범위가_실패해도_정상_빈_판정을_완료한_범위는_보존합니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class Targets:
        async def collect_targets(
            self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
        ) -> ProjectRelationInputDto:
            raise RuntimeError("후보 조회 실패")

    linker = LangGraphMeetingLinker(EmptyJudge(), Embedder(), POLICY, 4)
    request = replace(
        job, inputs=_ready_meeting(job.inputs), requested=frozenset({AnalysisRegion.RELATIONS})
    )
    outcomes = dict(
        [
            item
            async for item in _generation(Generator(), projects=Targets(), linker=linker).generate(
                request
            )
        ]
    )
    outcome = outcomes[AnalysisRegion.RELATIONS]

    assert (
        isinstance(outcome, RegionSuccessDto)
        and isinstance(outcome.result, RelationResultDto)
        and outcome.result.conflicts == outcome.result.meeting_links == ()
        and "exception_type=RuntimeError" in caplog.text
    )


async def test_판정할_후보가_없으면_모델을_호출하지_않고_빈_결과입니다(
    job: MeetingAnalysisJobDto,
) -> None:
    source = next(p for p in job.inputs.proposals if p.kind is ProposalKind.DECISION)
    request = replace(
        job,
        inputs=replace(job.inputs, proposals=(replace(source, resolves=None),), prior_notes=()),
        requested=frozenset({AnalysisRegion.RELATIONS}),
    )
    linker = LangGraphMeetingLinker(FailingJudge(), Embedder(), POLICY, 4)
    outcomes = dict(
        [item async for item in _generation(Generator(), linker=linker).generate(request)]
    )
    outcome = outcomes[AnalysisRegion.RELATIONS]

    assert isinstance(outcome, RegionSuccessDto) and outcome.result == RelationResultDto()
