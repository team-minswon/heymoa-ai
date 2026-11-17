"""벤치마크 원장이 변경을 연산마다 어떻게 쌓는지 봅니다.

계약이 정한 규칙은 docstring 에 `openapi3-server.yml` 의 필드를 적습니다. 계약에 설명이 없어 서버
구현을 따른 규칙은 그렇다고 적습니다.
"""

from dataclasses import replace

import pytest

from benchmarks.live.ledger import LedgerConflictError, LedgerProposal, ProposalLedger
from heymoa.application.dto.live import ChangeDto, ChangeResultDto, CitationDto, UtteranceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind

NOTE = Tsid(7)


def _cite(sequence: int, role: CitationRole = CitationRole.SUPPORTS) -> CitationDto:
    return CitationDto(
        UtteranceDto(Tsid(1000 + sequence), sequence, f"발화 {sequence}", None), role
    )


def _create(
    content: str, *citations: CitationDto, kind: ProposalKind = ProposalKind.DECISION
) -> ChangeDto:
    return ChangeDto(0, Operation.CREATE, None, kind, content, citations)


def _update(
    operation: Operation, head: LedgerProposal, *citations: CitationDto, content: str | None = None
) -> ChangeDto:
    return ChangeDto(0, operation, head.to_proposal(), None, content, citations)


def _ledger_with(content: str = "스테이징만 자동화합니다") -> tuple[ProposalLedger, LedgerProposal]:
    ledger = ProposalLedger()
    ledger.apply_changes(NOTE, (_create(content, _cite(3)),), from_sequence=1)
    return ledger, ledger.proposals(NOTE)[0]


def _applied(
    operation: Operation, *citations: CitationDto, content: str | None = None
) -> LedgerProposal:
    """명제 하나를 세운 뒤 다음 배치에서 변경 하나를 적용한 현재 판입니다."""
    ledger, head = _ledger_with()
    change = _update(operation, head, *citations, content=content)
    ledger.apply_changes(NOTE, (change,), from_sequence=7)
    return ledger.proposals(NOTE)[0]


def _created(*citations: CitationDto, from_sequence: int = 7) -> LedgerProposal:
    ledger = ProposalLedger()
    ledger.apply_changes(NOTE, (_create("새 명제", *citations),), from_sequence=from_sequence)
    return ledger.proposals(NOTE)[0]


def _resolved() -> ProposalLedger:
    ledger = ProposalLedger()
    ledger.apply_changes(
        NOTE, (_create("누가 롤백하나요", _cite(2), kind=ProposalKind.QUESTION),), from_sequence=1
    )
    question = ledger.proposals(NOTE)[0]
    answers = tuple(
        ChangeResultDto(index, ProposalKind.ACTION_ITEM, content, (_cite(7),))
        for index, content in enumerate(("서연이 롤백합니다", "도윤이 지표를 봅니다"))
    )
    resolve = ChangeDto(0, Operation.RESOLVE, question.to_proposal(), None, None, (), answers)
    ledger.apply_changes(NOTE, (resolve,), from_sequence=7)
    return ledger


def test_CREATE_는_첫_판을_세운다() -> None:
    """계약 `ProposalChangesResponse` 예시의 CREATE 가 `revisions[].revision: 1` 입니다."""
    assert _ledger_with()[1].revision == 1


def test_CREATE_는_열린_명제를_세운다() -> None:
    """계약 `revisions[].closeReason` 은 "OPEN 이면 null" 입니다."""
    assert _ledger_with()[1].close_reason is None


def test_CREATE_가_세운_명제의_id_는_다시_돌려도_같다() -> None:
    assert _ledger_with()[1].id == _ledger_with()[1].id


def test_AMEND_는_판을_올린다() -> None:
    """계약 `revisions` 는 "이 변경이 만든 판" 이고 REAFFIRM 만 빈 배열입니다."""
    amended = _applied(Operation.AMEND, _cite(8, CitationRole.CONDITIONS), content="운영은 뺍니다")
    assert amended.revision == 2


def test_AMEND_는_내용을_바꾼다() -> None:
    amended = _applied(Operation.AMEND, _cite(8, CitationRole.CONDITIONS), content="운영은 뺍니다")
    assert amended.content == "운영은 뺍니다"


def test_CORRECT_는_판을_올린다() -> None:
    """계약 `revisions` 는 "이 변경이 만든 판" 이고 REAFFIRM 만 빈 배열입니다."""
    corrected = _applied(Operation.CORRECT, _cite(8, CitationRole.REFUTES), content="금요일입니다")
    assert corrected.revision == 2


def test_RETRACT_는_판을_올린다() -> None:
    """계약 `revisions` 는 "이 변경이 만든 판" 이고 REAFFIRM 만 빈 배열이라 닫기도 판을 만듭니다."""
    assert _applied(Operation.RETRACT, _cite(8, CitationRole.RETRACTS)).revision == 2


def test_RETRACT_는_철회로_닫는다() -> None:
    """계약 `revisions[].closeReason` 의 `RETRACTED` 입니다."""
    retracted = _applied(Operation.RETRACT, _cite(8, CitationRole.RETRACTS))
    assert retracted.close_reason is CloseReason.RETRACTED


def test_RETRACT_로_닫힌_명제는_다음_스냅숏에_안_실린다() -> None:
    ledger, head = _ledger_with()
    retract = _update(Operation.RETRACT, head, _cite(8, CitationRole.RETRACTS))
    ledger.apply_changes(NOTE, (retract,), from_sequence=7)
    assert ledger.open_proposals(NOTE) == ()


def test_RESOLVE_는_질문의_판을_올린다() -> None:
    """계약 `revisions` 는 "RESOLVE 면 닫힌 질문 뒤에 결과들" 입니다."""
    assert _resolved().proposals(NOTE)[0].revision == 2


def test_RESOLVE_는_질문을_해결로_닫는다() -> None:
    """계약 `revisions[].closeReason` 의 `RESOLVED` 입니다."""
    assert _resolved().proposals(NOTE)[0].close_reason is CloseReason.RESOLVED


def test_RESOLVE_의_답은_첫_판이다() -> None:
    """계약 `revisions` 는 닫힌 질문 뒤에 결과들을 새 명제의 판으로 싣습니다."""
    assert [head.revision for head in _resolved().open_proposals(NOTE)] == [1, 1]


def test_RESOLVE_는_답마다_열린_명제를_세운다() -> None:
    assert [head.kind for head in _resolved().open_proposals(NOTE)] == [
        ProposalKind.ACTION_ITEM,
        ProposalKind.ACTION_ITEM,
    ]


def test_RESOLVE_는_질문의_마지막_근거_위치를_옮기지_않는다() -> None:
    """서버 pro-34 브랜치를 따릅니다. RESOLVE 는 질문에 인용을 붙이지 않고 답에만 붙입니다."""
    assert _resolved().proposals(NOTE)[0].last_evidence_sequence == 2


def test_REAFFIRM_은_판을_그대로_둔다() -> None:
    """계약 `addedCitationsRevision` 은 "REAFFIRM 이 인용을 더한 판" 이고 `revisions` 는 빈 배열입니다."""
    assert _applied(Operation.REAFFIRM, _cite(9)).revision == 1


def test_REAFFIRM_은_마지막_근거_위치를_늦춘다() -> None:
    assert _applied(Operation.REAFFIRM, _cite(9)).last_evidence_sequence == 9


def test_REAFFIRM_은_회의_분석에_넘길_인용을_누적한다() -> None:
    head = _applied(Operation.REAFFIRM, _cite(9))
    assert [citation.segment_id for citation in head.citations] == [Tsid(1003), Tsid(1009)]


def test_의미_고침_횟수는_첫_판_뒤로_오른_판_수다() -> None:
    """서버 pro-34 브랜치는 `aiSemanticRevisionCount` 를 판 번호에서 셉니다."""
    assert _applied(Operation.RETRACT, _cite(8, CitationRole.RETRACTS)).semantic_revisions == 1


def test_RESOLVE_답은_닫힌_질문의_판을_가리킨다() -> None:
    question, *answers = _resolved().proposals(NOTE)
    assert {answer.resolves for answer in answers} == {question.to_meeting_proposal().reference}


def test_낳은_위치는_배치_안_인용의_가장_이른_sequence_다() -> None:
    """서버 pro-34 브랜치를 따릅니다. 계약은 "명제가 태어난 sequence" 까지만 말합니다."""
    assert _created(_cite(9), _cite(8), from_sequence=7).created_sequence == 8


def test_낳은_위치는_배치_앞의_인용을_세지_않는다() -> None:
    """서버 pro-34 브랜치를 따릅니다. 앞 맥락 참조는 태어난 자리를 당기지 않습니다."""
    created = _created(_cite(2, CitationRole.REFERENCES), _cite(8), from_sequence=7)
    assert created.created_sequence == 8


def test_배치_안_인용이_없으면_낳은_위치는_배치_시작이다() -> None:
    """서버 pro-34 브랜치를 따릅니다."""
    created = _created(_cite(2, CitationRole.REFERENCES), from_sequence=7)
    assert created.created_sequence == 7


def test_마지막_근거_위치는_역할과_무관한_인용의_가장_늦은_sequence_다() -> None:
    """서버 pro-34 브랜치를 따릅니다. 인용이 낳은 위치보다 앞이어도 최댓값입니다."""
    created = _created(_cite(2, CitationRole.REFERENCES), from_sequence=7)
    assert created.last_evidence_sequence == 2


def test_한_배치의_여러_변경은_순서대로_적용된_최종_상태가_남는다() -> None:
    ledger = ProposalLedger()
    ledger.apply_changes(NOTE, (_create("가", _cite(2)), _create("나", _cite(3))), from_sequence=1)
    first, second = ledger.proposals(NOTE)
    ledger.apply_changes(
        NOTE,
        (
            _update(Operation.AMEND, first, _cite(8), content="가 고침"),
            _update(Operation.RETRACT, second, _cite(9, CitationRole.RETRACTS)),
        ),
        from_sequence=7,
    )
    assert [(head.content, head.close_reason) for head in ledger.proposals(NOTE)] == [
        ("가 고침", None),
        ("나", CloseReason.RETRACTED),
    ]


def test_적용한_변경마다_건드린_명제_id_를_돌려준다() -> None:
    ledger = ProposalLedger()
    touched = ledger.apply_changes(NOTE, (_create("가", _cite(2)),), from_sequence=1)
    assert touched == ((ledger.proposals(NOTE)[0].id,),)


def test_낡은_판을_겨냥하면_배치_전체를_거절한다() -> None:
    """계약 `expectedTargetRevision` 은 "대상 명제의 head 판. 다르면 422" 입니다."""
    ledger, head = _ledger_with()
    ledger.apply_changes(
        NOTE, (_update(Operation.AMEND, head, _cite(8), content="고침"),), from_sequence=7
    )
    with pytest.raises(LedgerConflictError):
        ledger.apply_changes(
            NOTE, (_update(Operation.AMEND, head, _cite(9), content="또 고침"),), from_sequence=7
        )


def test_한_배치가_같은_명제를_두_번_겨냥하면_거절한다() -> None:
    """서버 구현을 따릅니다. 서버는 run 안의 대상이 겹치면 판이 맞아도 적용 전에 거절합니다."""
    ledger, head = _ledger_with()
    amend = _update(Operation.AMEND, head, _cite(8), content="고침")
    reaffirm = _update(Operation.REAFFIRM, replace(head, revision=2), _cite(9))
    with pytest.raises(LedgerConflictError):
        ledger.apply_changes(NOTE, (amend, reaffirm), from_sequence=7)


def test_거절한_배치는_원장을_바꾸지_않는다() -> None:
    ledger, head = _ledger_with()
    stale = _update(Operation.AMEND, head, _cite(9), content="낡은 판 위 고침")
    ledger.apply_changes(
        NOTE, (_update(Operation.AMEND, head, _cite(8), content="고침"),), from_sequence=7
    )
    with pytest.raises(LedgerConflictError):
        ledger.apply_changes(NOTE, (_create("새 명제", _cite(10)), stale), from_sequence=7)
    assert len(ledger.proposals(NOTE)) == 1
