from dataclasses import replace

import pytest
from tests.unit.application.meeting_analysis.test_generation import Generator, Linker, _generation
from tests.unit.application.meeting_analysis.test_generation import job as job
from tests.unit.infrastructure.agent.meeting_analysis.test_approved_relation_graph import _project
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import POLICY, Embedder
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import MeetingLinkDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


@pytest.mark.parametrize("strong", [True, False])
async def test_승격과_같은_회의의_실제_판정을_새_결과에_함께_싣습니다(
    job: MeetingAnalysisJobDto, strong: bool
) -> None:
    project = _project(job.inputs, ProposalKind.DECISION)
    source = project.meeting.proposals[0]
    question = next(p for p in job.inputs.proposals if p.kind is ProposalKind.QUESTION)
    source = replace(
        source,
        citations=(replace(source.citations[0], segment_id=job.inputs.utterances[1].id),),
    )
    question = replace(
        question,
        citations=(replace(question.citations[0], segment_id=job.inputs.utterances[0].id),),
    )
    inputs = replace(project.meeting, proposals=(question, source))
    project = replace(project, meeting=inputs)

    class Targets:
        async def collect_targets(
            self, reader: KnowledgeReaderDto, meeting: MeetingInputDto
        ) -> ProjectRelationInputDto:
            return replace(project, meeting=meeting)

    model = Model(
        {"items": [{"p": "P1", "c": "C1", "fate": "이어짐", "reason": "비교 후보입니다."}]},
        replies={
            "RelationPairOutput": {
                "answers": [
                    {
                        "h": "H1",
                        "same_target": "예",
                        "team_decided": "예",
                        "incompatible": "예" if strong else "아니오",
                        "closed": "예" if strong else "아니오",
                        "replaces": "아니오",
                        "cancels": "아니오",
                        "continues": "예",
                        "reason": "근거를 확인했습니다.",
                    }
                ]
            }
        },
    )
    linker = LangGraphMeetingLinker(build(model).links, Embedder(), POLICY, 4)
    generator = Generator()
    request = replace(job, inputs=inputs, requested=frozenset({AnalysisRegion.RELATIONS}))
    results = dict(
        [
            item
            async for item in _generation(generator, projects=Targets(), linker=linker).generate(
                request
            )
        ]
    )
    outcome = results[AnalysisRegion.RELATIONS]
    assert (
        isinstance(outcome, RegionSuccessDto)
        and isinstance(outcome.result, RelationResultDto)
        and {
            (link.target_note_id, link.target, link.fate)
            for link in outcome.result.conflicts + outcome.result.meeting_links
        }
        == {
            (
                None,
                project.targets[0].reference,
                LinkFate.CONFLICTS_WITH if strong else LinkFate.SUCCEEDS,
            ),
            (
                inputs.note_id,
                question.reference,
                LinkFate.RESOLVES if strong else LinkFate.SUCCEEDS,
            ),
        }
        and (outcome.result.project_relations, outcome.result.task_changes) == ((), ())
        and model.invocations == 3
        and generator.calls == []
    )


async def test_승격_조회가_실패해도_성공한_회의_관계를_버리지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    source, target = job.inputs.proposals[:2]
    link = MeetingLinkDto(
        source.reference,
        job.inputs.note_id,
        target.reference,
        LinkFate.SUCCEEDS,
        (1,),
        "이어집니다.",
    )

    class Targets:
        async def collect_targets(
            self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
        ) -> ProjectRelationInputDto:
            raise RuntimeError("후보 조회 실패")

    class Links(Linker):
        async def link_meetings(
            self, inputs: MeetingInputDto, run_id: Tsid
        ) -> tuple[MeetingLinkDto, ...]:
            return (link,)

    results = dict(
        [
            item
            async for item in _generation(Generator(), projects=Targets(), linker=Links()).generate(
                job
            )
        ]
    )
    outcome = results[AnalysisRegion.RELATIONS]
    assert (
        isinstance(outcome, RegionSuccessDto)
        and isinstance(outcome.result, RelationResultDto)
        and outcome.result.meeting_links == (link,)
    )
