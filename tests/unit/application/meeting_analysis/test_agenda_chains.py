from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaSketchDto,
    PriorAgendaDto,
    PriorAgendaLinkDto,
    PriorNoteDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import AgendaSegment
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.agenda.agenda_chains import (
    AgendaJudgment,
    ancestors,
    chain_links,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_points import (
    AgendaPoint,
    current_points,
    known_parents,
    prior_points,
)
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


def vote(here: AgendaPoint, candidate: AgendaPoint, grade: str = "direct") -> AgendaJudgment:
    return AgendaJudgment(here, candidate, grade == "direct", grade == "earlier")


def test_같은_회의의_결과까지_합쳐_중간_단계를_남깁니다() -> None:
    a, b, c = point(1, 1), point(2, 1), point(2, 2)
    links = chain_links((b, c), (vote(c, a), vote(c, b), vote(b, a)))

    assert [(link.source_agenda_id, link.target_agenda_id) for link in links] == [
        (b.agenda_id, a.agenda_id),
        (c.agenda_id, b.agenda_id),
    ]


def test_새_안건_ref도_같은_회의_도착점으로_보냅니다() -> None:
    a = replace(point(1, 1), agenda_id=None, ref="a")
    b = replace(point(1, 2), agenda_id=None, ref="b")
    (link,) = chain_links((a, b), (vote(b, a),))

    assert (link.source_ref, link.target_ref, link.target_note_id) == ("b", "a", a.note_id)


@pytest.mark.parametrize("grade,expected", [("direct", 102), ("earlier", 102), ("none", 101)])
def test_관련_판정_중_가장_최근_안건을_고릅니다(grade: str, expected: int) -> None:
    a = point(1, 1)
    b, c = point(1, 2, a), point(2, 1)
    links = chain_links((c,), (vote(c, a), vote(c, b, grade)))

    assert [link.target_agenda_id for link in links] == [Tsid(expected)]


def test_관련_후보가_모두_이른_단계여도_최근_하나를_남깁니다() -> None:
    a, b, c = point(1, 1), point(1, 2), point(2, 1)
    links = chain_links((c,), (vote(c, a, "earlier"), vote(c, b, "earlier")))

    assert [link.target_agenda_id for link in links] == [b.agenda_id]


def test_순환과_없는_조상은_입력_범위에서_끊습니다() -> None:
    a = point(1, 1)
    b = point(1, 2, a)
    a = replace(a, previous=b.key)
    absent = replace(point(2, 1), previous=point(0, 1).key)

    assert known_parents((a, b, absent)) == {b.key: a.key}


def test_조상_탐색은_순환에서도_종료합니다() -> None:
    a, b = point(1, 1), point(1, 2)

    assert ancestors(b.key, {a.key: b.key, b.key: a.key}) == (a.key,)


def test_같은_회의_동점은_나중_안건을_고릅니다() -> None:
    a, b, c = point(1, 1), point(1, 2), point(2, 1)
    links = chain_links((c,), (vote(c, b), vote(c, a)))

    assert [link.target_agenda_id for link in links] == [b.agenda_id]


def test_뒤_안건을_앞_안건에_붙이는_판정은_버립니다() -> None:
    a, b = point(1, 1), point(1, 2)

    assert chain_links((a,), (vote(a, b),)) == ()


def test_안건_표현은_생성_요약없이_명제와_코드_결론을_읽습니다(meeting: MeetingInputDto) -> None:
    proposals = meeting.current_items
    segment = AgendaSegment("확정 제목", None, "a", False, tuple(p.reference for p in proposals))
    (here,) = current_points((segment,), meeting, POLICY.model_copy(update={"agenda_members": 1}))

    assert (
        here.sketch.title,
        here.sketch.lines,
        here.sketch.conclusions,
        here.sketch.started_at,
    ) == (
        "확정 제목",
        (f"({proposals[0].kind.value}) {proposals[0].content}",),
        tuple(p.content for p in proposals if p.kind.value in ("DECISION", "ACTION_ITEM"))[:1],
        None,
    )


def test_이전_안건은_입력_순서와_무관하게_회의_시각과_안건_순서를_보존합니다() -> None:
    older = PriorNoteDto(
        Tsid(1),
        datetime(2026, 10, 1, tzinfo=UTC),
        (),
        (PriorAgendaDto(Tsid(101), "앞 단계", False, (), ("옛 요약",), ("옛 결론",), ()),),
        (),
    )
    later = PriorNoteDto(
        Tsid(2),
        datetime(2026, 10, 2, tzinfo=UTC),
        (),
        (
            PriorAgendaDto(
                Tsid(201),
                "다음 단계",
                False,
                (),
                (),
                (),
                (),
                PriorAgendaLinkDto(Tsid(1), Tsid(101)),
            ),
        ),
        (),
    )
    points = prior_points((later, older), POLICY)

    assert (
        [p.order for p in points],
        known_parents(points),
        points[0].sketch.conclusions,
    ) == ([(1, 1), (2, 1)], {points[1].key: points[0].key}, ())


def test_자기_자신과_같은_순서와_미래_후보는_이른_단계_선택을_덮지_않습니다() -> None:
    past, here, future = point(1, 1), point(2, 1), point(3, 1)
    simultaneous = replace(here, agenda_id=Tsid(299))
    links = chain_links(
        (here,),
        (
            vote(here, past, "earlier"),
            vote(here, here),
            vote(here, simultaneous),
            vote(here, future),
        ),
    )
    assert [(link.source_agenda_id, link.target_agenda_id) for link in links] == [
        (here.agenda_id, past.agenda_id)
    ]
