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


def test_근거가_이_전사_안에_있으면_쓴다() -> None:
    ledger = CandidateLedger(candidates=(_candidate(),))

    assert ledger.usable_with(SPOKEN)


def test_근거가_이_전사_밖을_가리키면_원장을_안_쓴다() -> None:
    """다른 회의이거나 전사보다 나중에 읽힌 원장입니다. 실으면 없는 발화가 근거가 됩니다."""
    ledger = CandidateLedger(candidates=(_candidate(segment_id="01JSEGABSENT0"),))

    assert not ledger.usable_with(SPOKEN)


def test_열려_있는데_닫힌_사유가_있으면_안_쓴다() -> None:
    ledger = CandidateLedger(candidates=(_candidate(close_reason=CloseReason.RETRACTED),))

    assert not ledger.usable_with(SPOKEN)


def test_닫혔는데_사유가_없으면_안_쓴다() -> None:
    ledger = CandidateLedger(candidates=(_candidate(status=ProposalStatus.CLOSED),))

    assert not ledger.usable_with(SPOKEN)


def test_하나만_어긋나도_원장_전체를_안_쓴다() -> None:
    """일부만 믿으면 어느 항목이 검토된 것인지가 모호해집니다."""
    ledger = CandidateLedger(candidates=(_candidate(), _candidate(segment_id="01JSEGABSENT0")))

    assert not ledger.usable_with(SPOKEN)


def test_후보가_없으면_쓸_수_있는_원장이다() -> None:
    """정상적으로 읽었는데 후보가 0건인 회의입니다. 못 읽은 것과 다릅니다."""
    ledger = CandidateLedger(candidates=())

    assert ledger.usable_with(SPOKEN)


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
