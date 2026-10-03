from dataclasses import replace
from datetime import date

import pytest

from heymoa.application.dto.assignee import PersonAssigneeDto
from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidenceDto,
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
    ProjectSnapshotDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus


@pytest.fixture
def snapshot() -> ProjectSnapshotDto:
    evidence = ApprovedEvidenceDto(Tsid(1), Tsid(2), Tsid(3), "원본 발화")
    decision = ApprovedItemDto(
        ApprovedReferenceDto(Tsid(4), 1),
        ProposalKind.DECISION,
        "기존 결정",
        True,
        None,
        None,
        None,
        (evidence.id,),
    )
    action = ApprovedItemDto(
        ApprovedReferenceDto(Tsid(5), 2),
        ProposalKind.ACTION_ITEM,
        "기존 작업",
        True,
        TaskStatus.OPEN,
        PersonAssigneeDto(ParticipantKind.USER, Tsid(8), "민수"),
        date(2026, 9, 18),
        (evidence.id,),
    )
    relation = ApprovedRelationDto(
        Tsid(6),
        decision.reference,
        action.reference,
        "FUTURE_KIND",
        "새 의미",
        2,
        "승인한 근거",
        (evidence.id,),
    )
    return ProjectSnapshotDto(
        Tsid(7), None, 0, 1, True, True, (decision, action), (relation,), (evidence,)
    )


def test_과거_항목과_연결은_보존하되_현재_비교에서_제외합니다(snapshot: ProjectSnapshotDto) -> None:
    changed = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    assert (changed.current_items, changed.current_relations, changed.relations) == (
        (snapshot.items[1],),
        (),
        snapshot.relations,
    )


@pytest.mark.parametrize("invalid", ["duplicate", "revision", "evidence"])
def test_승인본_참조가_어긋나면_정상_빈_집합으로_처리하지_않습니다(
    snapshot: ProjectSnapshotDto, invalid: str
) -> None:
    with pytest.raises(ValueError):
        if invalid == "duplicate":
            replace(snapshot, items=(*snapshot.items, snapshot.items[0]))
        elif invalid == "revision":
            replace(
                snapshot,
                relations=(
                    replace(snapshot.relations[0], source=ApprovedReferenceDto(Tsid(4), 9)),
                ),
            )
        else:
            replace(snapshot, evidence=())


@pytest.mark.parametrize(
    "kind,status", [(ProposalKind.DECISION, TaskStatus.COMPLETED), (ProposalKind.ACTION_ITEM, None)]
)
def test_업무_상태는_명제_원장_상태와_분리합니다(
    snapshot: ProjectSnapshotDto, kind: ProposalKind, status: TaskStatus | None
) -> None:
    with pytest.raises(ValueError, match="업무 상태"):
        replace(snapshot.items[0], kind=kind, task_status=status)


def test_할_일이_아닌_승인_항목에는_담당_기한을_두지_않습니다(snapshot: ProjectSnapshotDto) -> None:
    with pytest.raises(ValueError, match="할 일에만"):
        replace(snapshot.items[0], due=date(2026, 9, 18))
