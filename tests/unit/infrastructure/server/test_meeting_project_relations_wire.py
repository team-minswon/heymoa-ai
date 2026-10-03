"""프로젝트 관계와 할 일 변경이 보관 본문에서 서버 wire 로 나가는 모양입니다."""

from datetime import date
from typing import Any

from heymoa.application.dto.assignee import ParticipantAssigneeDto, SpeakerAssigneeDto
from heymoa.application.dto.meeting_analysis.assignment import AssignmentDto
from heymoa.application.dto.meeting_analysis.input import ParticipantKind, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    FieldChangeDto,
    MeetingProjectRelationDto,
    TaskChangeDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.persistence.runs.meeting_archive import archive_region
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result

SOURCE = ProposalReferenceDto(Tsid(1), 1)
TARGET = ApprovedReferenceDto(Tsid(2), 3)
SOURCE_WIRE = {"proposalId": str(SOURCE.id), "revision": 1}
TARGET_WIRE = {"type": "APPROVED", "itemId": str(TARGET.id), "revision": 3}


def _wire(result: RelationResultDto) -> dict[str, Any]:
    archived = archive_region(AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(9), result))
    return parse_archived_result(archived).model_dump(mode="json")


def test_프로젝트_관계는_끝낼_표시와_도착_근거를_싣습니다() -> None:
    relation = MeetingProjectRelationDto(
        SOURCE,
        TARGET,
        ProposalKind.DECISION,
        ProjectRelationKind.REPLACES,
        RelationJudgment.PROPOSED,
        "이전 결정을 뒤집었습니다",
        None,
        (Tsid(10),),
    )
    assert _wire(RelationResultDto((), (), project_relations=(relation,)))["projectRelations"] == [
        {
            "source": SOURCE_WIRE,
            "target": TARGET_WIRE,
            "kind": "REPLACES",
            "label": "대체",
            "definitionVersion": 1,
            "judgment": "PROPOSED",
            "endsTarget": True,
            "reason": "이전 결정을 뒤집었습니다",
            "conditions": None,
            "citations": [str(Tsid(10))],
        }
    ]


def test_할_일_변경은_적은_필드만_보냅니다() -> None:
    change = TaskChangeDto(
        SOURCE,
        TARGET,
        TaskStatus.COMPLETED,
        None,
        FieldChangeDto(date(2026, 9, 20)),
        "끝냈습니다",
        (),
    )
    assert _wire(RelationResultDto((), (), task_changes=(change,)))["taskChanges"] == [
        {
            "proposal": SOURCE_WIRE,
            "target": TARGET_WIRE,
            "status": "COMPLETED",
            "due": {"value": "2026-09-20"},
            "reason": "끝냈습니다",
            "citations": [],
        }
    ]


def test_상태와_기한을_바꾸지_않는_할_일_변경은_두_필드를_싣지_않습니다() -> None:
    change = TaskChangeDto(SOURCE, TARGET, None, FieldChangeDto(None), None, "비움", ())
    body = _wire(RelationResultDto((), (), task_changes=(change,)))
    assert sorted(body["taskChanges"][0]) == [
        "assignee",
        "citations",
        "proposal",
        "reason",
        "target",
    ]


def test_담당_후보는_참여자와_화자_참조로_기한_후보는_날짜로_나갑니다() -> None:
    assignment = AssignmentDto(
        SOURCE,
        None,
        (ParticipantAssigneeDto(ParticipantKind.GUEST, Tsid(5)), SpeakerAssigneeDto("label:민수")),
        None,
        (date(2026, 9, 20),),
        (Tsid(10),),
    )
    assert _wire(RelationResultDto((), (), assignments=(assignment,)))["assignments"] == [
        {
            "proposal": SOURCE_WIRE,
            "assignee": None,
            "assigneeCandidates": [
                {"type": "PARTICIPANT", "participantType": "GUEST", "id": str(Tsid(5))},
                {"type": "SPEAKER", "speakerId": "label:민수"},
            ],
            "due": None,
            "dueCandidates": ["2026-09-20"],
            "citations": [str(Tsid(10))],
        }
    ]


def test_담당_변경은_화자_참조와_해제를_구별합니다() -> None:
    changes = (
        TaskChangeDto(
            SOURCE, TARGET, None, FieldChangeDto(SpeakerAssigneeDto("label:민수")), None, "맡김", ()
        ),
        TaskChangeDto(SOURCE, TARGET, None, FieldChangeDto(None), None, "비움", ()),
    )
    body = _wire(RelationResultDto((), (), task_changes=changes))
    assert [item["assignee"] for item in body["taskChanges"]] == [
        {"value": {"type": "SPEAKER", "speakerId": "label:민수"}},
        {"value": None},
    ]
