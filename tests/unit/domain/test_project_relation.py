import pytest

from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.task import TaskStatus


@pytest.mark.parametrize(
    "kind,source,target,accepted",
    [
        (ProjectRelationKind.REPLACES, ProposalKind.DECISION, ProposalKind.DECISION, True),
        (ProjectRelationKind.REPLACES, ProposalKind.ACTION_ITEM, ProposalKind.DECISION, False),
        (ProjectRelationKind.COMPLETES, ProposalKind.STATUS_REPORT, ProposalKind.ACTION_ITEM, True),
        (ProjectRelationKind.COMPLETES, ProposalKind.STATUS_REPORT, ProposalKind.QUESTION, False),
        (ProjectRelationKind.REFINES, ProposalKind.ACTION_ITEM, ProposalKind.ACTION_ITEM, True),
        (ProjectRelationKind.MENTIONS, ProposalKind.INSIGHT, ProposalKind.INSIGHT, True),
    ],
)
def test_종류별_프로젝트_관계는_검토본에서_승인본으로_판정합니다(
    kind: ProjectRelationKind, source: ProposalKind, target: ProposalKind, accepted: bool
) -> None:
    assert kind.accepts(source, target) is accepted


@pytest.mark.parametrize(
    "kind,target,ends",
    [
        (ProjectRelationKind.REPLACES, ProposalKind.DECISION, True),
        (ProjectRelationKind.REFINES, ProposalKind.DECISION, True),
        (ProjectRelationKind.REFINES, ProposalKind.ACTION_ITEM, False),
        (ProjectRelationKind.CONFLICTS_WITH, ProposalKind.DECISION, False),
    ],
)
def test_대체와_보강만_도착_노드를_끝내고_할_일은_끝내지_않습니다(
    kind: ProjectRelationKind, target: ProposalKind, ends: bool
) -> None:
    assert kind.is_ending(target) is ends


def test_완료와_취소만_도착_할_일의_상태를_정합니다() -> None:
    assert {
        kind: kind.definition.task_status
        for kind in ProjectRelationKind
        if kind.definition.task_status is not None
    } == {
        ProjectRelationKind.COMPLETES: TaskStatus.COMPLETED,
        ProjectRelationKind.CANCELS: TaskStatus.CANCELLED,
    }
