import pytest

from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

RELATIONS = load_policies().relations


def test_회의_관계_어휘는_실시간_관계_정책과_같습니다() -> None:
    assert [kind.value for kind in MeetingRelationKind] == list(RELATIONS.relations)


def test_반박만_부모_관계가_아닙니다() -> None:
    assert [kind for kind in MeetingRelationKind if not kind.is_parent()] == [
        MeetingRelationKind.CHALLENGES
    ]


@pytest.mark.parametrize(
    ("kind", "source", "target"),
    [
        (MeetingRelationKind.IMPLEMENTS, ProposalKind.ACTION_ITEM, ProposalKind.DECISION),
        (MeetingRelationKind.ADDRESSES, ProposalKind.ACTION_ITEM, ProposalKind.ISSUE),
        (MeetingRelationKind.SUPPORTS, ProposalKind.ISSUE, ProposalKind.DECISION),
    ],
)
def test_옛_어휘가_가리키던_쌍은_새_방향으로_받습니다(
    kind: MeetingRelationKind, source: ProposalKind, target: ProposalKind
) -> None:
    assert RELATIONS.accepts(kind.value, source, target)


@pytest.mark.parametrize(
    ("kind", "source", "target"),
    [
        (MeetingRelationKind.IMPLEMENTS, ProposalKind.DECISION, ProposalKind.ACTION_ITEM),
        (MeetingRelationKind.ADDRESSES, ProposalKind.ISSUE, ProposalKind.ACTION_ITEM),
    ],
)
def test_방향이_뒤집힌_옛_방향은_받지_않습니다(
    kind: MeetingRelationKind, source: ProposalKind, target: ProposalKind
) -> None:
    assert not RELATIONS.accepts(kind.value, source, target)


def test_관계_종류마다_사람이_읽는_이름이_있습니다() -> None:
    assert all(RELATIONS.rule(kind.value).label for kind in MeetingRelationKind)
