"""spec.md 의 revision 전이표를 그대로 검증합니다.

| Operation | Revision 전이 | content·kind·상태 | aiSemanticRevisionCount |
|---|---|---|---|
| CREATE   | 새 Candidate revision=1              | 모델 content·kind, OPEN/null | 0 |
| AMEND    | target n → n+1                       | 새 content, kind·상태 불변   | +1 |
| CORRECT  | target n → n+1                       | 새 content, kind·상태 불변   | +1 |
| RETRACT  | target n → n+1                       | content·kind 불변, CLOSED/RETRACTED | +1 |
| RESOLVE  | Question n → n+1, 결과 각 revision=1 | Question CLOSED/RESOLVED     | Question +1, 결과 0 |
| REAFFIRM | target n 유지                        | evidence 만 추가             | 불변 |
"""

import itertools

import pytest

from heymoa.application.dto.live import Change, ChangeResult, Citation, Proposal, Utterance
from heymoa.application.dto.live_context import CandidateHead
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    EvidenceRole,
    Operation,
)
from tests.replay.ledger import LedgerViolationError, ReferenceLedger

_IDS = ("0K9GVJT2C4Q2B", "0K9GVJT2C4Q2C", "0K9GVJT2C4Q2D", "0K9GVJT2C4Q2E", "0K9GVJT2C4Q2F")
_TARGET = parse_tsid("0K9GVJT2C4Q30")


def _ledger() -> ReferenceLedger:
    counter = itertools.count()
    return ReferenceLedger(new_id=lambda: parse_tsid(_IDS[next(counter)]))


def _segment(index: int = 0) -> Tsid:
    return parse_tsid(_IDS[index])


def _ev(role: EvidenceRole, sequence: int) -> Citation:
    return Citation(Utterance(_segment(sequence % len(_IDS)), sequence, "", None), role)


def _head(**overrides: object) -> CandidateHead:
    base: dict[str, object] = {
        "candidate_id": _TARGET,
        "ordinal": 1,
        "revision": 9,
        "kind": CandidateKind.STATUS_REPORT,
        "status": CandidateStatus.OPEN,
        "close_reason": None,
        "content": "오류율은 5%다",
        "created_sequence": 1,
        "last_evidence_sequence": 1,
        "ai_semantic_revision_count": 0,
    }
    return CandidateHead(**(base | overrides))  # type: ignore[arg-type]


def _target(candidate_id: Tsid = _TARGET, revision: int = 9) -> Proposal:
    """원장은 대상의 id 와 판만 봅니다. 나머지 칸은 자리 채움입니다."""
    return Proposal(candidate_id, revision, CandidateKind.STATUS_REPORT, "", False, 1, 1)


def _create(kind: CandidateKind, content: str, *citations: Citation, ordinal: int = 0) -> Change:
    return Change(ordinal, Operation.CREATE, None, kind, content, citations)


def _change(
    operation: Operation,
    target: Proposal,
    *citations: Citation,
    content: str | None = None,
    ordinal: int = 0,
) -> Change:
    return Change(ordinal, operation, target, None, content, citations)


def _resolve(target: Proposal, *results: ChangeResult) -> Change:
    return Change(0, Operation.RESOLVE, target, None, None, (), results)


def _result(ordinal: int, kind: CandidateKind, content: str, *citations: Citation) -> ChangeResult:
    return ChangeResult(ordinal, kind, content, citations)


def test_CREATE는_revision_1과_semantic_count_0으로_새_후보를_만든다() -> None:
    ledger = _ledger()
    ledger.apply(
        [
            _create(
                CandidateKind.DECISION,
                "금요일에 배포한다",
                _ev(EvidenceRole.SUPPORTS, 3),
                _ev(EvidenceRole.REFERENCES, 4),
            )
        ]
    )
    (created,) = ledger.candidates
    assert created.revision == 1
    assert created.ai_semantic_revision_count == 0
    assert created.status is CandidateStatus.OPEN
    assert created.close_reason is None
    assert created.kind is CandidateKind.DECISION
    assert created.created_sequence == 3, "createdSequence 는 SUPPORTS 의 최소 sequence 다"
    assert created.last_evidence_sequence == 4, "새로 귀속한 evidence sequence 의 최댓값이다"


@pytest.mark.parametrize("operation", [Operation.AMEND, Operation.CORRECT])
def test_AMEND와_CORRECT는_revision을_올리고_kind와_상태를_보존한다(operation: Operation) -> None:
    ledger = _ledger()
    ledger.seed([_head()])
    ledger.apply(
        [_change(operation, _target(), _ev(EvidenceRole.SUPPORTS, 2), content="오류율은 2%다")]
    )
    (updated,) = ledger.candidates
    assert updated.revision == 10
    assert updated.content == "오류율은 2%다"
    assert updated.kind is CandidateKind.STATUS_REPORT
    assert updated.status is CandidateStatus.OPEN
    assert updated.ai_semantic_revision_count == 1


def test_AMEND는_같은_content를_거절한다() -> None:
    ledger = _ledger()
    ledger.seed([_head()])
    with pytest.raises(LedgerViolationError):
        ledger.apply(
            [
                _change(
                    Operation.AMEND,
                    _target(),
                    _ev(EvidenceRole.SUPPORTS, 2),
                    content="오류율은 5%다",
                )
            ]
        )
    assert ledger.candidates[0].revision == 9, "거절되면 아무것도 바뀌지 않는다"


def test_RETRACT는_content를_두고_CLOSED_RETRACTED로_닫는다() -> None:
    ledger = _ledger()
    ledger.seed([_head()])
    ledger.apply([_change(Operation.RETRACT, _target(), _ev(EvidenceRole.RETRACTS, 5))])
    (closed,) = ledger.candidates
    assert closed.revision == 10
    assert closed.status is CandidateStatus.CLOSED
    assert closed.close_reason is CloseReason.RETRACTED
    assert closed.content == "오류율은 5%다", "content 는 불변이다"
    assert closed.ai_semantic_revision_count == 1


def test_RESOLVE는_Question을_닫고_결과를_revision_1로_만든다() -> None:
    ledger = _ledger()
    ledger.seed(
        [
            _head(
                kind=CandidateKind.QUESTION,
                content="배포가 끝났나요?",
                revision=4,
                last_evidence_sequence=1,
            )
        ]
    )
    ledger.apply(
        [
            _resolve(
                _target(revision=4),
                _result(
                    0,
                    CandidateKind.STATUS_REPORT,
                    "결제 API 배포가 완료됐다",
                    _ev(EvidenceRole.SUPPORTS, 2),
                ),
            )
        ]
    )
    question, result = ledger.candidates
    assert question.revision == 5
    assert question.status is CandidateStatus.CLOSED
    assert question.close_reason is CloseReason.RESOLVED
    assert question.content == "배포가 끝났나요?", "Question content 는 복사된다"
    assert question.last_evidence_sequence == 1, "Question closed revision 은 기존 값을 유지한다"
    assert question.ai_semantic_revision_count == 1
    assert result.revision == 1
    assert result.ai_semantic_revision_count == 0
    assert result.status is CandidateStatus.OPEN
    assert result.kind is CandidateKind.STATUS_REPORT
    assert result.last_evidence_sequence == 2, "결과는 자기 SUPPORTS 의 최대 sequence 를 쓴다"


def test_RESOLVE_결과에_QUESTION_kind는_거절한다() -> None:
    ledger = _ledger()
    ledger.seed([_head(kind=CandidateKind.QUESTION, revision=4)])
    with pytest.raises(LedgerViolationError):
        ledger.apply(
            [
                _resolve(
                    _target(revision=4),
                    _result(
                        0, CandidateKind.QUESTION, "또 다른 질문", _ev(EvidenceRole.SUPPORTS, 2)
                    ),
                )
            ]
        )
    assert ledger.candidates[0].status is CandidateStatus.OPEN


def test_REAFFIRM은_revision을_올리지_않고_evidence만_더한다() -> None:
    ledger = _ledger()
    ledger.seed([_head()])
    ledger.apply([_change(Operation.REAFFIRM, _target(), _ev(EvidenceRole.SUPPORTS, 7))])
    (same,) = ledger.candidates
    assert same.revision == 9, "revision 은 유지된다"
    assert same.ai_semantic_revision_count == 0, "semantic count 는 불변이다"
    assert same.last_evidence_sequence == 7, "새 evidence 가 있으면 전진한다"


def test_REAFFIRM_재전송은_no_op이고_lastEvidenceSequence도_안_움직인다() -> None:
    ledger = _ledger()
    ledger.seed([_head()])
    delta = _change(Operation.REAFFIRM, _target(), _ev(EvidenceRole.SUPPORTS, 7))
    ledger.apply([delta])
    ledger.apply([delta])
    (same,) = ledger.candidates
    assert same.revision == 9
    assert same.last_evidence_sequence == 7, "같은 tuple 재전송은 sequence 를 밀지 않는다"


def test_닫힌_후보는_target이_될_수_없다() -> None:
    ledger = _ledger()
    ledger.seed(
        [_head(status=CandidateStatus.CLOSED, close_reason=CloseReason.RETRACTED, revision=10)]
    )
    with pytest.raises(LedgerViolationError):
        ledger.apply(
            [_change(Operation.REAFFIRM, _target(revision=10), _ev(EvidenceRole.SUPPORTS, 7))]
        )


def test_revision이_어긋나면_거절한다() -> None:
    ledger = _ledger()
    ledger.seed([_head(revision=9)])
    with pytest.raises(LedgerViolationError):
        ledger.apply(
            [_change(Operation.RETRACT, _target(revision=8), _ev(EvidenceRole.RETRACTS, 5))]
        )


def test_apply_는_delta_마다_그것이_발급한_후보만_낸다() -> None:
    """한 cycle 이 여러 CREATE 를 내도 **delta 와 후보가 1:1 로 맞아야** 합니다.

    v082 에서 cycle 단위로 실려 나가, 세 CREATE 가 같은 후보 셋을 저마다 주장했습니다.
    고유 320 개가 짝 544 개로 부풀었고 **어느 delta 가 어느 후보를 만들었는지가 사라져서**
    루브릭이 채점 결과를 후보에 되붙일 수 없었습니다.
    """
    ledger = _ledger()
    issued = ledger.apply(
        [
            _create(CandidateKind.DECISION, content, _ev(EvidenceRole.SUPPORTS, 1), ordinal=index)
            for index, content in enumerate(("첫째", "둘째", "셋째"))
        ]
    )
    assert len(issued) == 3, "delta 와 자리가 맞아야 한다"
    assert all(len(made) == 1 for made in issued), "CREATE 하나는 후보 하나다"
    flat = [pair for made in issued for pair in made]
    assert len(flat) == len(set(flat)) == 3, "같은 후보가 두 delta 에 실리면 안 된다"
    assert [ordinal for _, ordinal in flat] == [1, 2, 3]
    assert [candidate_id for candidate_id, _ in flat] == [
        candidate.candidate_id.to_string() for candidate in ledger.candidates
    ], "발급 순서가 원장 순서와 같아야 한다"


def test_update_연산은_후보를_발급하지_않는다() -> None:
    ledger = _ledger()
    ledger.apply(
        [_create(CandidateKind.DECISION, "금요일에 배포한다", _ev(EvidenceRole.SUPPORTS, 1))]
    )
    target = ledger.candidates[0].candidate_id
    issued = ledger.apply(
        [
            _change(
                Operation.AMEND,
                _target(target, 1),
                _ev(EvidenceRole.SUPPORTS, 2),
                content="월요일에 배포한다",
            ),
            _change(
                Operation.REAFFIRM, _target(target, 2), _ev(EvidenceRole.SUPPORTS, 3), ordinal=1
            ),
        ]
    )
    assert issued == ((), ()), "AMEND·REAFFIRM 은 후보를 만들지 않는다"


def test_RESOLVE_는_결과마다_후보를_그_delta_자리에_낸다() -> None:
    ledger = _ledger()
    ledger.apply([_create(CandidateKind.QUESTION, "누가 맡나?", _ev(EvidenceRole.SUPPORTS, 1))])
    question = ledger.candidates[0].candidate_id
    issued = ledger.apply(
        [
            _resolve(
                _target(question, 1),
                _result(
                    0, CandidateKind.ACTION_ITEM, "민지가 맡는다", _ev(EvidenceRole.SUPPORTS, 2)
                ),
                _result(
                    1, CandidateKind.INSIGHT, "스테이징부터 본다", _ev(EvidenceRole.SUPPORTS, 3)
                ),
            )
        ]
    )
    assert len(issued) == 1, "delta 하나이므로 자리도 하나다"
    assert len(issued[0]) == 2, "결과 둘이 그 delta 자리에 함께 실린다"
    assert [ordinal for _, ordinal in issued[0]] == [2, 3]


def test_거절된_run_은_아무_delta_도_후보를_남기지_않는다() -> None:
    ledger = _ledger()
    ledger.apply(
        [_create(CandidateKind.DECISION, "금요일에 배포한다", _ev(EvidenceRole.SUPPORTS, 1))]
    )
    before = len(ledger.candidates)
    with pytest.raises(LedgerViolationError):
        ledger.apply(
            [
                _create(CandidateKind.INSIGHT, "살아남으면 안 된다", _ev(EvidenceRole.SUPPORTS, 2)),
                _change(
                    Operation.AMEND,
                    _target(parse_tsid("0K9GVJT2C4Q39"), 1),
                    _ev(EvidenceRole.SUPPORTS, 3),
                    content="모르는 후보",
                    ordinal=1,
                ),
            ]
        )
    assert len(ledger.candidates) == before, "앞선 CREATE 도 되돌려진다"
