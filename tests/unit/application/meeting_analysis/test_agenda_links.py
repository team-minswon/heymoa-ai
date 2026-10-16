"""안건 이어짐 답 거르기입니다. 이번 안건마다 이어짐으로 답한 후보 가운데 바로 앞 안건 하나만 냅니다.

가장 최근 회의의 안건이 먼저이고, 같은 회의 안에서는 후보 순서(임베딩이 가까운 순)가 먼저입니다.
"""

from datetime import UTC, datetime

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.agenda_links import (
    AgendaLinkCall,
    HereAgenda,
    PriorAgenda,
    agenda_links_from,
)

SKETCH = AgendaSketchDto("안건", ())
OLD, RECENT = datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 10, 8, tzinfo=UTC)
CALL = AgendaLinkCall(
    AgendaLinkInputDto(
        (AgendaLinkHereDto(SKETCH, (0, 1, 2)), AgendaLinkHereDto(SKETCH, (3,))), (SKETCH,) * 4
    ),
    (HereAgenda(None, "new-1", SKETCH), HereAgenda(Tsid(5), None, SKETCH)),
    (
        PriorAgenda(Tsid(90), OLD, Tsid(100), SKETCH),
        PriorAgenda(Tsid(91), RECENT, Tsid(101), SKETCH),
        PriorAgenda(Tsid(91), RECENT, Tsid(102), SKETCH),
        PriorAgenda(Tsid(91), RECENT, Tsid(103), SKETCH),
    ),
)
"""첫 안건의 후보는 가까운 순서로 A1(옛 회의)·A2·A3(최근 회의)이고, 둘째 안건의 후보는 A4 하나입니다."""


def _targets(*drafts: AgendaLinkDraftDto) -> list[Tsid | None]:
    return [link.target_agenda_id for link in agenda_links_from(CALL, drafts)]


def test_더_가까워도_옛_회의보다_최근_회의의_안건을_냅니다() -> None:
    drafts = (AgendaLinkDraftDto(0, 0, True), AgendaLinkDraftDto(0, 2, True))
    assert _targets(*drafts) == [Tsid(102)]


def test_같은_회의_안에서는_임베딩이_가까운_안건을_냅니다() -> None:
    drafts = (AgendaLinkDraftDto(0, 2, True), AgendaLinkDraftDto(0, 1, True))
    assert _targets(*drafts) == [Tsid(101)]


def test_이어짐이_아닌_답은_내지_않습니다() -> None:
    assert _targets(AgendaLinkDraftDto(0, 1, False), AgendaLinkDraftDto(0, 0, True)) == [Tsid(100)]


def test_그_안건의_후보가_아닌_앞선_안건은_버립니다() -> None:
    assert _targets(AgendaLinkDraftDto(1, 0, True)) == []


def test_안건마다_하나씩_냅니다() -> None:
    drafts = (AgendaLinkDraftDto(0, 0, True), AgendaLinkDraftDto(1, 3, True))
    assert _targets(*drafts) == [Tsid(100), Tsid(103)]
