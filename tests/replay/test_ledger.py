"""재생 보고가 쓰는 모양으로 벤치마크 원장을 감싼 것을 봅니다.

적용 규칙 자체는 `tests/unit/benchmarks/live/test_ledger.py` 가 봅니다. 여기는 변경마다 세운 명제를 그
변경 자리에 내는지만 봅니다 — 배치 단위로 내면 한 배치의 CREATE 셋이 같은 명제 셋을 저마다 주장합니다.
"""

import pytest

from benchmarks.live.ledger import LedgerConflictError
from heymoa.application.dto.live import (
    ChangeDto,
    ChangeResultDto,
    CitationDto,
    ProposalDto,
    UtteranceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from tests.replay.ledger import ReplayLedger

_NOTE = Tsid(7)


def _cite(sequence: int, role: CitationRole = CitationRole.SUPPORTS) -> CitationDto:
    return CitationDto(UtteranceDto(Tsid(1000 + sequence), sequence, "", None), role)


def _create(content: str, sequence: int, kind: ProposalKind = ProposalKind.DECISION) -> ChangeDto:
    return ChangeDto(0, Operation.CREATE, None, kind, content, (_cite(sequence),))


def _update(operation: Operation, target: ProposalDto, citation: CitationDto) -> ChangeDto:
    content = None if operation in (Operation.RETRACT, Operation.REAFFIRM) else "고침"
    return ChangeDto(0, operation, target, None, content, (citation,))


def _three_created() -> tuple[ReplayLedger, tuple[tuple[tuple[str, int], ...], ...]]:
    ledger = ReplayLedger(_NOTE)
    issued = ledger.apply(
        [_create(content, 1) for content in ("첫째", "둘째", "셋째")], from_sequence=1
    )
    return ledger, issued


def test_CREATE_는_변경마다_세운_명제_하나를_낸다() -> None:
    assert [len(made) for made in _three_created()[1]] == [1, 1, 1]


def test_세운_명제의_순번은_세운_순서다() -> None:
    assert [ordinal for made in _three_created()[1] for _, ordinal in made] == [1, 2, 3]


def test_낸_명제_id_는_원장_순서와_같다() -> None:
    ledger, issued = _three_created()
    assert [proposal_id for made in issued for proposal_id, _ in made] == [
        candidate.id.to_string() for candidate in ledger.candidates
    ]


def test_갱신_연산은_명제를_내지_않는다() -> None:
    ledger, _ = _three_created()
    first, second, _ = ledger.candidates
    issued = ledger.apply(
        [
            _update(Operation.AMEND, first, _cite(8)),
            _update(Operation.REAFFIRM, second, _cite(9)),
        ],
        from_sequence=7,
    )
    assert issued == ((), ())


def test_RESOLVE_는_답을_그_변경_자리에_낸다() -> None:
    ledger = ReplayLedger(_NOTE)
    ledger.apply([_create("누가 맡나?", 1, ProposalKind.QUESTION)], from_sequence=1)
    answers = (
        ChangeResultDto(0, ProposalKind.ACTION_ITEM, "민지가 맡는다", (_cite(2),)),
        ChangeResultDto(1, ProposalKind.INSIGHT, "스테이징부터 본다", (_cite(3),)),
    )
    resolve = ChangeDto(0, Operation.RESOLVE, ledger.candidates[0], None, None, (), answers)
    issued = ledger.apply([resolve], from_sequence=2)
    assert [[ordinal for _, ordinal in made] for made in issued] == [[2, 3]]


def test_다음_스냅숏에는_열린_명제만_싣는다() -> None:
    ledger, _ = _three_created()
    retract = _update(Operation.RETRACT, ledger.candidates[0], _cite(8, CitationRole.RETRACTS))
    ledger.apply([retract], from_sequence=7)
    assert [candidate.content for candidate in ledger.open_candidates] == ["둘째", "셋째"]


def test_거절된_run_은_명제를_남기지_않는다() -> None:
    ledger, _ = _three_created()
    unknown = ProposalDto(Tsid(99), 1, ProposalKind.DECISION, "", False, 1, 1)
    with pytest.raises(LedgerConflictError):
        ledger.apply(
            [_create("살아남으면 안 된다", 8), _update(Operation.AMEND, unknown, _cite(8))],
            from_sequence=7,
        )
    assert len(ledger.candidates) == 3
