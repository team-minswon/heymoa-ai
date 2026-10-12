import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.summary import (
    AgendaSectionDto,
    SummaryResultDto,
    SummarySentenceDto,
)
from heymoa.application.identifiers.tsid import Tsid

DECISION = ProposalReferenceDto(Tsid(2), 1)
INSIGHT = ProposalReferenceDto(Tsid(3), 1)
OUTSIDE = ProposalReferenceDto(Tsid(9), 1)


def sentence(*proposals: ProposalReferenceDto) -> SummarySentenceDto:
    return SummarySentenceDto("결정했습니다.", proposals)


def section(**changes: object) -> AgendaSectionDto:
    fields: dict[str, object] = {
        "ordinal": 1,
        "agenda_id": None,
        "ref": "new-1",
        "title": "일정",
        "completed": False,
        "members": (DECISION, INSIGHT),
        "description": (),
        "conclusions": (sentence(DECISION),),
        "open_items": (),
    }
    return AgendaSectionDto(**{**fields, **changes})  # type: ignore[arg-type]


def test_요약_문장에는_명제_참조가_필요합니다() -> None:
    with pytest.raises(ValueError, match="명제 참조"):
        SummarySentenceDto("결정했습니다.", ())


def test_안건은_id_와_임시_참조를_함께_갖지_않습니다() -> None:
    with pytest.raises(ValueError, match="임시 참조"):
        section(agenda_id=Tsid(7), ref="a1")


def test_안건은_id_와_임시_참조_중_하나는_갖습니다() -> None:
    """둘 다 없으면 server 가 SUMMARY callback 전체를 거절합니다."""
    with pytest.raises(ValueError, match="임시 참조"):
        section(agenda_id=None, ref=None)


def test_안건_문장은_그_안건의_명제만_가리킵니다() -> None:
    with pytest.raises(ValueError, match="밖"):
        section(open_items=(sentence(OUTSIDE),))


def test_명제는_한_안건에만_놓입니다() -> None:
    with pytest.raises(ValueError, match="한 안건"):
        SummaryResultDto("한 줄", (), (section(), section(ordinal=2)))


def test_안건_순번은_1부터_빈틈없이_이어집니다() -> None:
    with pytest.raises(ValueError, match="순번"):
        SummaryResultDto("한 줄", (), (section(ordinal=2),))


def test_안건_없음_회의도_한_줄_요약과_결정을_가집니다() -> None:
    summary = SummaryResultDto("한 줄", (sentence(DECISION),), ())

    assert (summary.headline, summary.sections) == ("한 줄", ())


def test_결정_문장은_어느_안건에도_없는_명제를_가리킬_수_있습니다() -> None:
    summary = SummaryResultDto("한 줄", (sentence(OUTSIDE),), (section(),))

    assert summary.decisions == (sentence(OUTSIDE),)


def test_안건_없는_빈_요약을_만듭니다() -> None:
    assert SummaryResultDto(None, (), ()).sections == ()


def test_안건이_있으면_한_줄_요약이_있어야_합니다() -> None:
    with pytest.raises(ValueError, match="한 줄 요약"):
        SummaryResultDto(None, (), (section(),))


def test_빈_글의_한_줄_요약은_받지_않습니다() -> None:
    with pytest.raises(ValueError, match="한 줄 요약"):
        SummaryResultDto("  ", (), (section(),))


def test_안건의_명제는_중복될_수_없습니다() -> None:
    with pytest.raises(ValueError, match="중복"):
        section(members=(DECISION, DECISION), conclusions=())


def test_다루지_않은_안건은_명제_없이_제목만으로_놓입니다() -> None:
    planned = section(ref="a1", title="예산", members=(), conclusions=())

    assert (planned.title, planned.members) == ("예산", ())
