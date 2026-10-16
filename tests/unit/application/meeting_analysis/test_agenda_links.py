from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaSketchDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.agenda_links import (
    agenda_judgments,
    agenda_link_calls,
    within_calls,
)
from heymoa.application.services.meeting_analysis.relations.agenda_points import AgendaPoint
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().meeting_analysis.meeting_links


def point(meeting: int, ordinal: int, previous: AgendaPoint | None = None) -> AgendaPoint:
    return AgendaPoint(
        Tsid(meeting),
        Tsid(meeting * 100 + ordinal),
        None,
        AgendaSketchDto("안건", (), meeting_order=meeting, ordinal=ordinal),
        previous.key if previous else None,
    )


def test_첫_회의도_앞선_모든_안건을_세_안건씩_묶어_판정합니다() -> None:
    points = tuple(point(1, i) for i in range(1, 6))
    calls = within_calls(points, POLICY)

    assert [
        (
            [here.agenda_id for here in call.heres],
            [[call.pool[i].agenda_id for i in here.candidates] for here in call.inputs.heres],
        )
        for call in calls
    ] == [
        (
            [Tsid(102), Tsid(103)],
            [[Tsid(101)], [Tsid(101), Tsid(102)]],
        ),
        (
            [Tsid(104), Tsid(105)],
            [[Tsid(101), Tsid(102), Tsid(103)], [Tsid(101), Tsid(102), Tsid(103), Tsid(104)]],
        ),
    ]


def test_의미_후보의_최신_사슬_끝과_조상_문맥을_함께_보냅니다() -> None:
    a = point(1, 1)
    b = point(2, 1, a)
    c = point(3, 1, b)
    here = point(4, 1)
    (call,) = agenda_link_calls(
        (here,),
        (a, b, c),
        ((1.0, 0.0),),
        ((1.0, 0.0), (0.5, 0.0), (0.1, 0.0)),
        POLICY.model_copy(update={"agenda_candidates": 1}),
    )

    assert (
        [call.pool[i].key for i in call.inputs.heres[0].candidates],
        [[call.pool[i].key for i in chain] for chain in call.inputs.chains],
    ) == ([a.key, c.key], [[a.key, b.key, c.key]])


def test_여러_후보의_사슬_끝은_중복하지_않습니다() -> None:
    a = point(1, 1)
    b = point(1, 2, a)
    c = point(1, 3, b)
    (call,) = agenda_link_calls(
        (point(2, 1),), (a, b, c), ((1.0,),), ((0.9,), (0.8,), (0.1,)), POLICY
    )

    assert len(call.inputs.heres[0].candidates) == 3


def test_후보와_이번_안건의_범위를_벗어난_답은_버립니다() -> None:
    (call,) = within_calls(tuple(point(1, i) for i in range(1, 4)), POLICY)
    drafts = (
        AgendaLinkDraftDto(0, 1, True),
        AgendaLinkDraftDto(-1, 0, True),
        AgendaLinkDraftDto(99, 0, True),
        AgendaLinkDraftDto(0, -1, True),
        AgendaLinkDraftDto(0, 0, False, True),
    )

    assert [
        (vote.here.agenda_id, vote.candidate.agenda_id, vote.earlier)
        for vote in agenda_judgments(call, drafts)
    ] == [(Tsid(102), Tsid(101), True)]


def test_같은_쌍의_중복_답은_첫_판정만_남깁니다() -> None:
    (call,) = within_calls((point(1, 1), point(1, 2)), POLICY)
    drafts = (AgendaLinkDraftDto(0, 0, False), AgendaLinkDraftDto(0, 0, True))

    assert [vote.linked for vote in agenda_judgments(call, drafts)] == [False]


@pytest.mark.parametrize("vectors", [(), ((1.0,), (1.0,)), ((float("nan"),),), ((),)])
def test_비거나_잘못된_임베딩으로_성공_후보를_만들지_않습니다(
    vectors: tuple[tuple[float, ...], ...],
) -> None:
    with pytest.raises(ValueError):
        agenda_link_calls((point(2, 1),), (point(1, 1),), ((1.0,),), vectors, POLICY)


def test_후보_임베딩의_차원이_다르면_실패합니다() -> None:
    with pytest.raises(ValueError, match="차원"):
        agenda_link_calls((point(2, 1),), (point(1, 1),), ((1.0,),), ((1.0, 0.0),), POLICY)


def test_알려지지_않은_조상은_후보_문맥에_만들지_않습니다() -> None:
    prior = replace(point(1, 1), previous=point(0, 1).key)
    (call,) = agenda_link_calls((point(2, 1),), (prior,), ((1.0,),), ((1.0,),), POLICY)

    assert call.inputs.chains == ()
