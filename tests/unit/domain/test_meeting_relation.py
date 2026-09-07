import pytest

from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind


@pytest.mark.parametrize(
    "kind,source,target",
    [
        (MeetingRelationKind.EXECUTES, ProposalKind.DECISION, ProposalKind.ACTION_ITEM),
        (MeetingRelationKind.BACKGROUND, ProposalKind.ISSUE, ProposalKind.DECISION),
        (MeetingRelationKind.RESOLVES, ProposalKind.DECISION, ProposalKind.ISSUE),
        (MeetingRelationKind.RESPONDS_TO, ProposalKind.ISSUE, ProposalKind.ACTION_ITEM),
    ],
)
def test_회의_관계는_지정된_방향만_허용합니다(
    kind: MeetingRelationKind,
    source: ProposalKind,
    target: ProposalKind,
) -> None:
    accepted = {
        (left, right)
        for left in ProposalKind
        for right in ProposalKind
        if kind.accepts(left, right)
    }
    assert accepted == {(source, target)}
