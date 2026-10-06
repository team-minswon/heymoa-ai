import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.summary import (
    AgendaSectionDto,
    SummaryResultDto,
    SummarySentenceDto,
)
from heymoa.application.identifiers.tsid import Tsid

AGENDA = ProposalReferenceDto(Tsid(1), 1)
DECISION = ProposalReferenceDto(Tsid(2), 1)
INSIGHT = ProposalReferenceDto(Tsid(3), 1)
OUTSIDE = ProposalReferenceDto(Tsid(9), 1)


def sentence(*proposals: ProposalReferenceDto) -> SummarySentenceDto:
    return SummarySentenceDto("결정했습니다.", proposals)


def section(**changes: object) -> AgendaSectionDto:
    fields: dict[str, object] = {
        "ordinal": 1,
        "title": "일정",
        "agenda": AGENDA,
        "members": (AGENDA, DECISION, INSIGHT),
        "description": (),
        "conclusions": (sentence(DECISION),),
        "open_items": (),
    }
    return AgendaSectionDto(**{**fields, **changes})  # type: ignore[arg-type]


def test_요약_문장에는_명제_참조가_필요합니다() -> None:
    with pytest.raises(ValueError, match="명제 참조"):
        SummarySentenceDto("결정했습니다.", ())


def test_안건의_AGENDA_명제는_그_안건의_명제입니다() -> None:
    with pytest.raises(ValueError, match="AGENDA"):
        section(agenda=OUTSIDE)


def test_안건_문장은_그_안건의_명제만_가리킵니다() -> None:
    with pytest.raises(ValueError, match="밖"):
        section(open_items=(sentence(OUTSIDE),))


def test_명제는_한_안건에만_놓입니다() -> None:
    with pytest.raises(ValueError, match="한 안건"):
        SummaryResultDto("한 줄", (), (section(), section(ordinal=2)))


def test_안건_순번은_1부터_빈틈없이_이어집니다() -> None:
    with pytest.raises(ValueError, match="순번"):
        SummaryResultDto("한 줄", (), (section(ordinal=2),))


def test_안건이_없으면_한_줄_요약도_없습니다() -> None:
    with pytest.raises(ValueError, match="한 줄 요약"):
        SummaryResultDto("한 줄", (), ())


def test_결정_문장은_안건에_놓인_명제만_가리킵니다() -> None:
    with pytest.raises(ValueError, match="결정"):
        SummaryResultDto("한 줄", (sentence(OUTSIDE),), (section(),))


def test_안건_없는_빈_요약을_만듭니다() -> None:
    assert SummaryResultDto(None, (), ()).sections == ()


def test_안건이_있으면_한_줄_요약이_있어야_합니다() -> None:
    with pytest.raises(ValueError, match="한 줄 요약"):
        SummaryResultDto(None, (), (section(),))


def test_빈_글의_한_줄_요약은_받지_않습니다() -> None:
    with pytest.raises(ValueError, match="한 줄 요약"):
        SummaryResultDto("  ", (), (section(),))


def test_안건이_없으면_결정도_없습니다() -> None:
    with pytest.raises(ValueError, match="결정"):
        SummaryResultDto(None, (sentence(DECISION),), ())


@pytest.mark.parametrize("members", [(), (DECISION, DECISION)])
def test_안건의_명제는_비거나_중복될_수_없습니다(members: tuple[ProposalReferenceDto, ...]) -> None:
    with pytest.raises(ValueError, match="비었거나 중복"):
        section(agenda=None, members=members, conclusions=())
