import pytest

from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind


@pytest.mark.parametrize(
    "kind,source,target",
    [
        (MeetingRelationKind.EXECUTES, ProposalKind.DECISION, ProposalKind.ACTION_ITEM),
        (MeetingRelationKind.BACKGROUND, ProposalKind.ISSUE, ProposalKind.DECISION),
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
        (
            MeetingRelationKind.RESOLVES,
            {
                (ProposalKind.DECISION, ProposalKind.ISSUE),
                (ProposalKind.DECISION, ProposalKind.QUESTION),
            },
        ),
        (
            MeetingRelationKind.EXPLAINS,
            {
                (ProposalKind.INSIGHT, ProposalKind.ISSUE),
                (ProposalKind.INSIGHT, ProposalKind.QUESTION),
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


def test_해결_제안은_질문을_받으면서_정의_version_이_올랐습니다() -> None:
    """저장된 v1 제안은 그대로 두고 새 제안만 v2 로 해석합니다."""
    assert MeetingRelationKind.RESOLVES.definition.version == 2
