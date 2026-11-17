from dataclasses import replace

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import POLICY, Embedder
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


def _project(meeting: MeetingInputDto, kind: ProposalKind) -> ProjectRelationInputDto:
    source = next(p for p in meeting.current_items if p.kind is ProposalKind.DECISION)
    meeting = replace(meeting, proposals=(replace(source, resolves=None),))
    target = ApprovedItemDto(
        ApprovedReferenceDto(Tsid(900), 3),
        kind,
        "현재 승인된 비교 대상입니다.",
        True,
        TaskStatus.OPEN if kind is ProposalKind.ACTION_ITEM else None,
        None,
        None,
        (),
    )
    return ProjectRelationInputDto(
        meeting,
        (ProjectRelationSourceDto(source.reference, (target.reference,)),),
        (target,),
        (),
    )


@pytest.mark.parametrize(
    ("kind", "updates", "expected"),
    [
        (ProposalKind.ISSUE, {}, LinkFate.SUCCEEDS),
        (ProposalKind.QUESTION, {"closed": "예"}, LinkFate.RESOLVES),
        (ProposalKind.DECISION, {"incompatible": "예"}, LinkFate.CONFLICTS_WITH),
        (ProposalKind.DECISION, {"incompatible": "예", "replaces": "예"}, LinkFate.SUPERSEDES),
        (ProposalKind.ACTION_ITEM, {"cancels": "예"}, LinkFate.CANCELS),
    ],
)
async def test_승격_후보도_같은_두_단계로_판정하고_승격_참조를_유지합니다(
    meeting: MeetingInputDto,
    kind: ProposalKind,
    updates: dict[str, str],
    expected: LinkFate,
) -> None:
    project = _project(meeting, kind)
    model = Model(
        {
            "items": [
                {
                    "p": "P1",
                    "c": "C1",
                    "fate": "취소" if kind is ProposalKind.ACTION_ITEM else "이어짐",
                    "reason": "후보 근거",
                }
            ]
        },
        replies={
            "RelationPairOutput": {
                "answers": [
                    {
                        "h": "H1",
                        "same_target": "예",
                        "team_decided": "예",
                        "incompatible": "아니오",
                        "replaces": "아니오",
                        "cancels": "아니오",
                        "closed": "아니오",
                        "continues": "예",
                        "reason": "검증 근거",
                        **updates,
                    }
                ]
            }
        },
    )
    linker = LangGraphMeetingLinker(build(model).links, Embedder(), POLICY, 4)
    result = await linker.analyze_projects(project, Tsid(90))

    assert (
        [(link.target_note_id, link.target, link.fate) for link in result.links],
        model.invocations,
    ) == (
        [(None, project.targets[0].reference, expected)],
        2,
    )


async def test_완료된_승격_할_일은_모델을_부르기_전에_뺍니다(meeting: MeetingInputDto) -> None:
    project = _project(meeting, ProposalKind.ACTION_ITEM)
    project = replace(
        project, targets=(replace(project.targets[0], task_status=TaskStatus.COMPLETED),)
    )
    model = Model({"items": []})
    result = await LangGraphMeetingLinker(
        build(model).links, Embedder(), POLICY, 4
    ).analyze_projects(project, Tsid(90))

    assert (result.links, model.invocations) == ((), 0)


async def test_조회에_함께_온_이웃은_그_명제의_후보_참조가_아니면_판정하지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    project = _project(meeting, ProposalKind.DECISION)
    project = replace(project, sources=(replace(project.sources[0], candidates=()),))
    model = Model({"items": []})
    result = await LangGraphMeetingLinker(
        build(model).links, Embedder(), POLICY, 4
    ).analyze_projects(project, Tsid(90))

    assert (result.links, model.invocations) == ((), 0)
