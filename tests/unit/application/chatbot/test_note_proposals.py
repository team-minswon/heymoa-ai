"""피드의 판들을 명제별 이력으로 접는 규칙.

번복은 판이 쌓이는 것이라, 접기가 틀리면 지도가 옛 값을 지금 기준으로 싣습니다.
"""

import pytest

from heymoa.application.dto.notes import NoteProposalsDto, ProposalRevisionDto
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

NOTE = "0NOTE00000001"
FIRST, SECOND = "0K9GVJT2C4Q2A", "0K9GVJT2C4Q2B"


def _revision(
    number: int,
    content: str = "11월 3일에 제출한다",
    *,
    status: ProposalStatus = ProposalStatus.OPEN,
    reason: CloseReason | None = None,
    cited: tuple[int, ...] = (10,),
) -> ProposalRevisionDto:
    return ProposalRevisionDto(number, ProposalKind.DECISION, status, reason, content, cited)


def test_대체한_판이_지금_기준이다() -> None:
    folded = NoteProposalsDto.from_revisions(
        NOTE, [(FIRST, _revision(1)), (FIRST, _revision(2, "11월 17일에 제출한다"))]
    )

    assert folded.proposals[0].latest.content == "11월 17일에 제출한다"


def test_닫은_판이_오면_닫힌_명제다() -> None:
    closed = _revision(2, status=ProposalStatus.CLOSED, reason=CloseReason.RETRACTED)
    folded = NoteProposalsDto.from_revisions(NOTE, [(FIRST, _revision(1)), (FIRST, closed)])

    assert folded.proposals[0].latest.close_reason is CloseReason.RETRACTED


def test_판은_번호_순으로_선다() -> None:
    """피드는 오래된 순이지만 RESOLVE 가 다른 명제의 판을 한 행에 싣습니다. 순서는 판 번호가 정합니다."""
    folded = NoteProposalsDto.from_revisions(
        NOTE, [(FIRST, _revision(2, "나중")), (FIRST, _revision(1, "처음"))]
    )

    assert [each.revision for each in folded.proposals[0].revisions] == [1, 2]


def test_명제는_처음_선_순서다() -> None:
    folded = NoteProposalsDto.from_revisions(
        NOTE, [(SECOND, _revision(1)), (FIRST, _revision(1)), (SECOND, _revision(2))]
    )

    assert [each.proposal_id for each in folded.proposals] == [SECOND, FIRST]


def test_같은_판이_다른_내용으로_두_번_오면_거절한다() -> None:
    """판은 불변입니다. 같은 번호가 다른 내용이면 어느 쪽이 맞는지 모릅니다."""
    with pytest.raises(ValueError, match="판"):
        NoteProposalsDto.from_revisions(
            NOTE, [(FIRST, _revision(1)), (FIRST, _revision(1, "다른 내용"))]
        )


def test_열린_판에_닫힌_이유가_있으면_만들지_않는다() -> None:
    with pytest.raises(ValueError, match="닫힌 이유"):
        _revision(1, reason=CloseReason.RETRACTED)


def test_찾는_명제가_없으면_비운다() -> None:
    assert NoteProposalsDto.from_revisions(NOTE, []).find(FIRST) is None


def test_인용_구간은_앞뒤로_넓히고_겹치면_합친다() -> None:
    folded = NoteProposalsDto.from_revisions(
        NOTE, [(FIRST, _revision(1, cited=(10, 12))), (FIRST, _revision(2, "새 값", cited=(40,)))]
    )

    assert folded.proposals[0].cited_ranges(2) == ((8, 14), (38, 42))


def test_인용_구간은_첫_발화_앞으로_가지_않는다() -> None:
    folded = NoteProposalsDto.from_revisions(NOTE, [(FIRST, _revision(1, cited=(1,)))])

    assert folded.proposals[0].cited_ranges(3) == ((1, 4),)
