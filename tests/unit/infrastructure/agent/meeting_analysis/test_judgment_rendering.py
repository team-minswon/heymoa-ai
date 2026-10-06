"""담당·기한과 프로젝트 대비의 모델 입력 렌더입니다. 모델에게 보인 번호가 선별이 되돌리는 참조와 같아야 합니다.

회의 fixture 의 할 일 표는 T1(id 3)·T2(id 4)·T3(id 7)이고, 여기서는 T1 을 철회해 앞자리를 비웁니다.
"""

import json
from dataclasses import replace

import pytest
from tests.unit.application.knowledge_graph.graph_double import item, relation

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.references import resolve_label, resolve_slot
from heymoa.application.services.meeting_analysis.relations.assignments import (
    select_assignment_windows,
)
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.rendering.meeting_assignments import render_assignment_input
from heymoa.infrastructure.rendering.meeting_project_relations import (
    render_project_relation_input,
)


@pytest.fixture
def retracted(meeting: MeetingInputDto) -> MeetingInputDto:
    first = ProposalReferenceDto(Tsid(3), 1)
    return replace(
        meeting,
        proposals=tuple(
            replace(item, status=ProposalStatus.CLOSED, close_reason=CloseReason.RETRACTED)
            if item.reference == first
            else item
            for item in meeting.proposals
        ),
    )


def test_철회한_할_일이_앞에_있어도_보인_할_일_번호는_같은_할_일로_되돌아갑니다(
    retracted: MeetingInputDto,
) -> None:
    inputs = select_assignment_windows(retracted, 3)
    rendered = json.loads(render_assignment_input(inputs))
    assert [
        resolve_slot(retracted, ProposalKind.ACTION_ITEM, item["number"])
        for item in rendered["action_items"]
    ] == [window.proposal for window in inputs.windows]


def test_철회한_명제가_앞에_있어도_보인_명제_라벨은_같은_명제로_되돌아갑니다(
    retracted: MeetingInputDto,
) -> None:
    sources = tuple(
        ProjectRelationSourceDto(item.reference, ()) for item in retracted.current_items
    )
    rendered = json.loads(
        render_project_relation_input(ProjectRelationInputDto(retracted, sources, (), ()))
    )
    assert [resolve_label(retracted, item["label"]) for item in rendered["proposals"]] == [
        source.proposal for source in sources
    ]


def test_이유가_없는_저장된_관계는_이유_칸을_싣지_않습니다(meeting: MeetingInputDto) -> None:
    earlier, later = item(1), item(2)
    unexplained = replace(relation(10, later, earlier), reason=None, evidence=())
    inputs = ProjectRelationInputDto(meeting, (), (earlier, later), (unexplained,))
    stored = json.loads(render_project_relation_input(inputs))["project_relations"]
    assert "reason" not in stored[0]
