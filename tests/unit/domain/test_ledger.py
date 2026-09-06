"""원장을 이 전사와 함께 쓸 수 있는지 판정하는 자리입니다."""

from dataclasses import replace

from heymoa.domain.entities.ledger import (
    MAX_CONTENT_CODE_POINTS,
    CandidateLedger,
    LedgerCandidate,
    LedgerEvidence,
    LedgerRejection,
)
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

SPOKEN = {"01JSEG0000000", "01JSEG0000001"}


def _candidate(
    *,
    segment_id: str = "01JSEG0000000",
    status: ProposalStatus = ProposalStatus.OPEN,
    close_reason: CloseReason | None = None,
) -> LedgerCandidate:
    return LedgerCandidate(
        candidate_id="01JCAND000001",
        revision=1,
        kind=ProposalKind.DECISION,
        status=status,
        close_reason=close_reason,
        content="목요일에 배포한다",
        evidence=(LedgerEvidence(segment_id=segment_id, sequence=1, role=CitationRole.SUPPORTS),),
    )


def test_질문이_아닌데_답변됨이면_안_쓴다() -> None:
    """`RESOLVED`는 `QUESTION`에만 허용합니다. 어긴 원장은 우리가 모르는 규칙으로 만든 것입니다."""
    wrong = _candidate(status=ProposalStatus.CLOSED, close_reason=CloseReason.RESOLVED)

    assert CandidateLedger(candidates=(wrong,)).rejection(SPOKEN) is LedgerRejection.STATE_MISMATCH


def test_revision이_0이면_안_쓴다() -> None:
    """발행 스키마는 `minimum: 1`인데 런타임은 관대해서 여기서 한 번 더 봅니다."""
    ledger = CandidateLedger(candidates=(replace(_candidate(), revision=0),))

    assert ledger.rejection(SPOKEN) is LedgerRejection.FIELD_OUT_OF_RANGE


def test_내용이_비면_안_쓴다() -> None:
    ledger = CandidateLedger(candidates=(replace(_candidate(), content=""),))

    assert ledger.rejection(SPOKEN) is LedgerRejection.FIELD_OUT_OF_RANGE


def test_내용이_상한을_넘으면_안_쓴다() -> None:
    long = replace(_candidate(), content="가" * (MAX_CONTENT_CODE_POINTS + 1))

    assert (
        CandidateLedger(candidates=(long,)).rejection(SPOKEN) is LedgerRejection.FIELD_OUT_OF_RANGE
    )


def test_전사_밖_근거의_사유는_따로_센다() -> None:
    """사유가 지표 축이라 종류를 섞으면 무엇을 고쳐야 하는지 모릅니다."""
    outside = _candidate(segment_id="01JSEGABSENT0")

    assert (
        CandidateLedger(candidates=(outside,)).rejection(SPOKEN) is LedgerRejection.UNKNOWN_SEGMENT
    )


def test_쓸_수_있으면_사유가_없다() -> None:
    assert CandidateLedger(candidates=(_candidate(),)).rejection(SPOKEN) is None
