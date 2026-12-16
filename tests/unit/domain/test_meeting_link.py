import pytest

from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition, LinkFate


@pytest.mark.parametrize(
    ("source", "target", "answers", "expected"),
    [
        (
            "DECISION",
            "QUESTION",
            {"same_target": "예", "team_decided": "예", "closed": "예"},
            "RESOLVES",
        ),
        (
            "DECISION",
            "ISSUE",
            {"same_target": "예", "team_decided": "예", "closed": "아니오", "continues": "예"},
            "SUCCEEDS",
        ),
        (
            "DECISION",
            "DECISION",
            {
                "same_target": "예",
                "team_decided": "예",
                "incompatible": "예",
                "replaces": "예",
                "cancels": "예",
            },
            "SUPERSEDES",
        ),
        (
            "DECISION",
            "DECISION",
            {
                "same_target": "예",
                "team_decided": "예",
                "incompatible": "예",
                "replaces": "아니오",
                "continues": "예",
            },
            "CONFLICTS_WITH",
        ),
        (
            "DECISION",
            "DECISION",
            {
                "same_target": "예",
                "team_decided": "예",
                "incompatible": "아니오",
                "replaces": "아니오",
                "continues": "예",
            },
            "SUCCEEDS",
        ),
        (
            "DECISION",
            "ACTION_ITEM",
            {"same_target": "예", "team_decided": "예", "cancels": "예"},
            "CANCELS",
        ),
        (
            "ACTION_ITEM",
            "ACTION_ITEM",
            {"same_target": "예", "team_decided": "예", "cancels": "예"},
            "CANCELS",
        ),
        (
            "ACTION_ITEM",
            "ACTION_ITEM",
            {"same_target": "예", "team_decided": "모름", "incompatible": "예"},
            "CONFLICTS_WITH",
        ),
        (
            "ACTION_ITEM",
            "ACTION_ITEM",
            {"same_target": "예", "team_decided": "예", "incompatible": "예", "replaces": "예"},
            "CONFLICTS_WITH",
        ),
        (
            "DECISION",
            "DECISION",
            {"same_target": "모름", "team_decided": "예", "cancels": "예"},
            None,
        ),
        (
            "DECISION",
            "DECISION",
            {"same_target": "예", "team_decided": "모름", "cancels": "예"},
            None,
        ),
        ("DECISION", "ISSUE", {"same_target": "예", "team_decided": "예", "closed": "모름"}, None),
        ("QUESTION", "DECISION", {"same_target": "예", "team_decided": "예", "closed": "예"}, None),
        (
            "ACTION_ITEM",
            "DECISION",
            {"same_target": "예", "team_decided": "예", "cancels": "예"},
            None,
        ),
        (
            "DECISION",
            "ACTION_ITEM",
            {"same_target": "예", "incompatible": "예", "continues": "예"},
            None,
        ),
        ("ACTION_ITEM", "ACTION_ITEM", {"same_target": "예", "continues": "아니오"}, None),
        ("DECISION", "DECISION", {"same_target": "예", "continues": "모름"}, None),
        ("DECISION", "DECISION", {}, None),
    ],
)
def test_엄격한_조건표와_종류_짝으로_관계를_정합니다(
    source: str, target: str, answers: dict[str, str], expected: str | None
) -> None:
    actual = LinkFate.from_answers(
        ProposalKind(source),
        ProposalKind(target),
        {LinkCondition(key): LinkAnswer(value) for key, value in answers.items()},
    )

    assert actual == expected


def test_취소는_충돌보다_우선합니다() -> None:
    assert (
        LinkFate.from_answers(
            ProposalKind.ACTION_ITEM,
            ProposalKind.ACTION_ITEM,
            {
                LinkCondition.SAME_TARGET: LinkAnswer.YES,
                LinkCondition.TEAM_DECIDED: LinkAnswer.YES,
                LinkCondition.CANCELS: LinkAnswer.YES,
                LinkCondition.INCOMPATIBLE: LinkAnswer.YES,
            },
        )
        is LinkFate.CANCELS
    )
