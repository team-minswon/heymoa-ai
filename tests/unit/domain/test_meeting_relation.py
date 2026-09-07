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


@pytest.mark.parametrize(
    "kind,expected",
    [
        (
            MeetingRelationKind.BELONGS_TO,
            {
                (ProposalKind.DECISION, ProposalKind.AGENDA),
                (ProposalKind.ACTION_ITEM, ProposalKind.AGENDA),
                (ProposalKind.ISSUE, ProposalKind.AGENDA),
                (ProposalKind.QUESTION, ProposalKind.AGENDA),
                (ProposalKind.STATUS_REPORT, ProposalKind.AGENDA),
                (ProposalKind.INSIGHT, ProposalKind.AGENDA),
            },
        ),
        (
            MeetingRelationKind.REPORTS_PROGRESS,
            {
                (ProposalKind.STATUS_REPORT, ProposalKind.DECISION),
                (ProposalKind.STATUS_REPORT, ProposalKind.ACTION_ITEM),
                (ProposalKind.STATUS_REPORT, ProposalKind.ISSUE),
            },
        ),
        (
            MeetingRelationKind.SUPPORTS_DECISION,
            {
                (ProposalKind.INSIGHT, ProposalKind.DECISION),
            },
        ),
    ],
)
def test_추가_관계는_종류별_의미가_맞는_방향만_허용합니다(
    kind: MeetingRelationKind, expected: set[tuple[ProposalKind, ProposalKind]]
) -> None:
    assert {
        (source, target)
        for source in ProposalKind
        for target in ProposalKind
        if kind.accepts(source, target)
    } == expected
