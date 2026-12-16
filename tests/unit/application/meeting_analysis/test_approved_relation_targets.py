from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    approved_relation_targets,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().meeting_analysis.meeting_links


def task(status: TaskStatus) -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(Tsid(1), 3),
        ProposalKind.ACTION_ITEM,
        "배포합니다.",
        True,
        status,
        None,
        None,
        (),
    )


def test_명시적으로_완료된_승격_할_일은_비교_대상에서_제외합니다() -> None:
    assert approved_relation_targets((task(TaskStatus.COMPLETED),), POLICY) == ()


@pytest.mark.parametrize("status", [TaskStatus.OPEN, TaskStatus.CANCELLED])
def test_완료_상태가_아닌_항목의_참조와_종류를_보존합니다(status: TaskStatus) -> None:
    original = task(status)
    (target,) = approved_relation_targets((original,), POLICY)

    assert (target.note_id, target.reference, target.kind, target.content) == (
        None,
        original.reference,
        ProposalKind.ACTION_ITEM,
        original.content,
    )


def test_현재가_아닌_승격_판은_후보로_되살리지_않습니다() -> None:
    assert approved_relation_targets((replace(task(TaskStatus.OPEN), current=False),), POLICY) == ()


def test_업무_상태가_없는_승격_결정도_비교합니다() -> None:
    decision = replace(task(TaskStatus.OPEN), kind=ProposalKind.DECISION, task_status=None)
    (target,) = approved_relation_targets((decision,), POLICY)

    assert target.reference == decision.reference
