import pytest

from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind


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
