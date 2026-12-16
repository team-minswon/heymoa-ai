"""회의 간 명제 연결의 후보·검증 답 거르기입니다. 모델 답이 틀려도 그 답만 빠지고, 조건이 모두 「예」인 것만 나갑니다."""

from datetime import UTC, datetime

import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkCandidateProposalDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
    MeetingLinkDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationTargetDto
from heymoa.application.dto.meeting_analysis.result import RelationResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    hypotheses_from,
    links_from,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition, LinkFate


def _past(n: int, kind: ProposalKind = ProposalKind.ISSUE) -> RelationTargetDto:
    return RelationTargetDto(
        Tsid(90),
        ProposalReferenceDto(Tsid(n), 1),
        kind,
        "지난",
        (),
        datetime(2026, 10, 1, tzinfo=UTC),
    )


def _here(n: int, candidates: tuple[int, ...]) -> LinkCandidateProposalDto:
    return LinkCandidateProposalDto(
        ProposalReferenceDto(Tsid(n), 1), ProposalKind.DECISION, "이번", (), candidates
    )


CALL = LinkCandidateInputDto(
    (_here(1, (0,)), _here(2, (1,))), (_past(10), _past(11, ProposalKind.DECISION))
)


def _draft(proposal: int, past: int | None, fate: LinkFate) -> LinkHypothesisDraftDto:
    return LinkHypothesisDraftDto(proposal, past, fate, "이유")


def test_그_명제에_보인_후보가_아닌_항목을_고른_답은_버립니다() -> None:
    assert hypotheses_from(CALL, (_draft(0, 1, LinkFate.SUPERSEDES),)) == ()


def test_후보_밖_답을_버린_뒤_같은_명제의_다음_답을_받습니다() -> None:
    drafts = (_draft(0, 1, LinkFate.SUPERSEDES), _draft(0, 0, LinkFate.RESOLVES))
    assert [h.past.reference.id for h in hypotheses_from(CALL, drafts)] == [Tsid(10)]


def test_명제마다_첫_답_하나만_받습니다() -> None:
    drafts = (_draft(0, 0, LinkFate.RESOLVES), _draft(0, 0, LinkFate.CANCELS))
    assert [h.fate for h in hypotheses_from(CALL, drafts)] == [LinkFate.RESOLVES]


def test_화면에_내지_않는_관계는_검증_전에_버립니다() -> None:
    assert hypotheses_from(CALL, (_draft(0, 0, LinkFate.REINFORCES),)) == ()


def test_완료_보고는_검증_전에_버립니다() -> None:
    assert hypotheses_from(CALL, (_draft(1, 1, LinkFate.COMPLETES),)) == ()


def _verified(answers: dict[LinkCondition, LinkAnswer]) -> tuple[LinkFate, ...]:
    (hypothesis,) = hypotheses_from(CALL, (_draft(0, 0, LinkFate.RESOLVES),))
    batch = LinkVerifyInputDto((hypothesis,))
    return tuple(link.fate for link in links_from(batch, (LinkAnswerDraftDto(0, answers, "근거"),)))


def test_조건이_모두_예면_연결을_냅니다() -> None:
    assert _verified(dict.fromkeys(LinkCondition, LinkAnswer.YES)) == (LinkFate.RESOLVES,)


def test_전체_닫힘을_모르면_이어짐_근거가_있을_때만_약하게_냅니다() -> None:
    answers = dict.fromkeys(LinkCondition, LinkAnswer.YES) | {
        LinkCondition.CLOSED: LinkAnswer.UNKNOWN
    }
    assert _verified(answers) == (LinkFate.SUCCEEDS,)


def test_전체_닫힘과_이어짐을_모두_모르면_연결을_내지_않습니다() -> None:
    answers = dict.fromkeys(LinkCondition, LinkAnswer.YES) | {
        LinkCondition.CLOSED: LinkAnswer.UNKNOWN,
        LinkCondition.CONTINUES: LinkAnswer.UNKNOWN,
    }
    assert _verified(answers) == ()


def test_후보의_이어짐도_검증으로_보냅니다() -> None:
    assert [item.fate for item in hypotheses_from(CALL, (_draft(0, 0, LinkFate.SUCCEEDS),))] == [
        LinkFate.SUCCEEDS
    ]


def test_후보가_없다는_첫_답을_뒤의_중복_답으로_뒤집지_않습니다() -> None:
    assert (
        hypotheses_from(CALL, (_draft(0, None, LinkFate.NEW), _draft(0, 0, LinkFate.RESOLVES)))
        == ()
    )


@pytest.mark.parametrize("index", [-1, 2, 99])
def test_범위_밖_현재_명제_번호는_버립니다(index: int) -> None:
    assert hypotheses_from(CALL, (_draft(index, 0, LinkFate.RESOLVES),)) == ()


def test_검증의_중복_답은_첫_판정만_받습니다() -> None:
    (hypothesis,) = hypotheses_from(CALL, (_draft(0, 0, LinkFate.RESOLVES),))
    assert (
        links_from(
            LinkVerifyInputDto((hypothesis,)),
            (
                LinkAnswerDraftDto(0, {}, "근거 없음"),
                LinkAnswerDraftDto(0, dict.fromkeys(LinkCondition, LinkAnswer.YES), "뒤의 중복 답"),
            ),
        )
        == ()
    )


def _relation(fate: LinkFate) -> MeetingLinkDto:
    return MeetingLinkDto(
        ProposalReferenceDto(Tsid(1), 1),
        Tsid(90),
        ProposalReferenceDto(Tsid(10), 1),
        fate,
        (1,),
        "판정 근거",
    )


def test_약한_이어짐은_강한_관계_목록에_두지_않습니다() -> None:
    with pytest.raises(ValueError, match="강한 관계"):
        RelationResultDto(conflicts=(_relation(LinkFate.SUCCEEDS),))


def test_같은_쌍을_충돌과_이어짐으로_중복_전송하지_않습니다() -> None:
    with pytest.raises(ValueError, match="중복 전송"):
        RelationResultDto(
            conflicts=(_relation(LinkFate.CONFLICTS_WITH),),
            meeting_links=(_relation(LinkFate.SUCCEEDS),),
        )
