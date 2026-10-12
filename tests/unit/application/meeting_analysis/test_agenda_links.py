"""안건 이어짐 답 거르기입니다. 이번 안건마다 이어짐으로 답한 후보 가운데 임베딩이 가장 가까운 하나만 냅니다."""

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
CALL = AgendaLinkCall(
    AgendaLinkInputDto(
        (AgendaLinkHereDto(SKETCH, (2, 0)), AgendaLinkHereDto(SKETCH, (1,))), (SKETCH,) * 3
    ),
    (HereAgenda(None, "new-1", SKETCH), HereAgenda(Tsid(5), None, SKETCH)),
    tuple(PriorAgenda(Tsid(90), Tsid(100 + n), SKETCH) for n in range(3)),
)
"""첫 안건의 후보는 가까운 순서로 A3, A1 이고, 둘째 안건의 후보는 A2 하나입니다."""


def _targets(*drafts: AgendaLinkDraftDto) -> list[Tsid]:
    return [link.target_agenda_id for link in agenda_links_from(CALL, drafts)]


def test_이어짐으로_답한_후보가_여럿이면_가장_가까운_하나만_냅니다() -> None:
    drafts = (AgendaLinkDraftDto(0, 0, True), AgendaLinkDraftDto(0, 2, True))
    assert _targets(*drafts) == [Tsid(102)]


def test_이어짐이_아닌_답은_내지_않습니다() -> None:
    assert _targets(AgendaLinkDraftDto(0, 2, False), AgendaLinkDraftDto(0, 0, True)) == [Tsid(100)]


def test_그_안건의_후보가_아닌_앞선_안건은_버립니다() -> None:
    assert _targets(AgendaLinkDraftDto(1, 0, True)) == []


def test_안건마다_하나씩_냅니다() -> None:
    drafts = (AgendaLinkDraftDto(0, 0, True), AgendaLinkDraftDto(1, 1, True))
    assert _targets(*drafts) == [Tsid(100), Tsid(101)]
