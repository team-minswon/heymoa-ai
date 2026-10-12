"""회의 간 명제 연결의 후보·검증 답 거르기입니다. 모델 답이 틀려도 그 답만 빠지고, 조건이 모두 「예」인 것만 나갑니다."""

from datetime import UTC, datetime

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkCandidateProposalDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
    PastItemDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    hypotheses_from,
    links_from,
)
from heymoa.domain.value_objects.meeting_link import LinkAnswer, LinkCondition, LinkFate
from heymoa.domain.value_objects.proposal import ProposalKind


def _past(n: int, kind: ProposalKind = ProposalKind.ISSUE) -> PastItemDto:
    return PastItemDto(
        Tsid(90),
        datetime(2026, 10, 1, tzinfo=UTC),
        ProposalReferenceDto(Tsid(n), 1),
        kind,
        "지난",
        (),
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


def test_지난_결정에_붙은_완료는_승계라_버립니다() -> None:
    assert hypotheses_from(CALL, (_draft(1, 1, LinkFate.COMPLETES),)) == ()


def _verified(answers: dict[LinkCondition, LinkAnswer]) -> int:
    (hypothesis,) = hypotheses_from(CALL, (_draft(0, 0, LinkFate.RESOLVES),))
    batch = LinkVerifyInputDto((hypothesis,))
    return len(links_from(batch, (LinkAnswerDraftDto(0, answers, "근거"),)))


def test_조건이_모두_예면_연결을_냅니다() -> None:
    assert _verified(dict.fromkeys(LinkCondition, LinkAnswer.YES)) == 1


def test_필요한_조건_하나라도_모름이면_연결을_내지_않습니다() -> None:
    answers = dict.fromkeys(LinkCondition, LinkAnswer.YES) | {
        LinkCondition.CLOSED: LinkAnswer.UNKNOWN
    }
    assert _verified(answers) == 0
