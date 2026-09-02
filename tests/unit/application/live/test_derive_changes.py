"""모델 명제 → 원장 변경 파생. 표 한 줄에 테스트 하나입니다."""

from dataclasses import replace

from tsidpy import TSID

from heymoa.application.dto.live import (
    CitedLine,
    ModelInput,
    Proposal,
    ProposalOutput,
    ShortlistedProposal,
    Utterance,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.derive_changes import Derivation, derive_changes
from heymoa.domain.value_objects.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind, SelectionChannel

POLICY = ClassificationPolicy()


class _Codec(TokenCodec):
    @property
    def version(self) -> str:
        return "test"

    def size_of(self, text: str) -> int:
        return len(text)

    def longest_suffix(self, text: str, budget: int) -> tuple[str, int]:
        return text[-budget:], max(0, len(text) - budget)


def _utterance(sequence: int) -> Utterance:
    return Utterance(TSID(sequence), sequence, f"발화 {sequence}", None)


def _proposal(
    number: int, kind: ProposalKind = ProposalKind.DECISION, closed: bool = False
) -> Proposal:
    return Proposal(TSID(100 + number), 1, kind, f"명제 {number}", closed, 1, 1)


def _input(*proposals: Proposal) -> ModelInput:
    return ModelInput(
        window=(),
        batch=(_utterance(1), _utterance(2)),
        proposals=tuple(ShortlistedProposal(p, SelectionChannel.SURFACE, ()) for p in proposals),
    )


def _output(**overrides: object) -> ProposalOutput:
    base = ProposalOutput(
        existing=None,
        kind=ProposalKind.DECISION,
        content="새 내용",
        closed=False,
        answers=None,
        citations=(CitedLine(1, CitationRole.SUPPORTS),),
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def _derive(model_input: ModelInput, *outputs: ProposalOutput) -> Derivation:
    return derive_changes(model_input, [(o, {}) for o in outputs], _Codec(), POLICY)


def test_기존이_없으면_CREATE다() -> None:
    derived = _derive(_input(), _output())

    assert [c.operation for c in derived.changes] == [Operation.CREATE]


def test_기존과_내용이_있고_REFUTES가_없으면_AMEND다() -> None:
    derived = _derive(_input(_proposal(1)), _output(existing=1))

    assert derived.changes[0].operation is Operation.AMEND


def test_REFUTES가_있으면_CORRECT이고_SUPPORTS를_같은_줄로_파생한다() -> None:
    derived = _derive(
        _input(_proposal(1)),
        _output(existing=1, citations=(CitedLine(2, CitationRole.REFUTES),)),
    )

    change = derived.changes[0]
    assert (change.operation, [c.role for c in change.citations]) == (
        Operation.CORRECT,
        [CitationRole.REFUTES, CitationRole.SUPPORTS],
    )


def test_닫힘이면_RETRACT다() -> None:
    derived = _derive(
        _input(_proposal(1)),
        _output(
            existing=1, content=None, closed=True, citations=(CitedLine(1, CitationRole.RETRACTS),)
        ),
    )

    assert derived.changes[0].operation is Operation.RETRACT


def test_내용이_없으면_REAFFIRM이다() -> None:
    derived = _derive(_input(_proposal(1)), _output(existing=1, content=None))

    assert derived.changes[0].operation is Operation.REAFFIRM


def test_같은_질문의_답들은_한_RESOLVE로_묶인다() -> None:
    question = _proposal(1, ProposalKind.QUESTION)
    derived = _derive(
        _input(question),
        _output(answers=1, content="답 하나"),
        _output(answers=1, content="답 둘", kind=ProposalKind.ACTION_ITEM),
    )

    change = derived.changes[0]
    assert (
        len(derived.changes),
        change.operation,
        len(change.results),
        derived.semantic_units,
    ) == (
        1,
        Operation.RESOLVE,
        2,
        2,
    )


def test_내용이_기존과_같으면_버린다() -> None:
    derived = _derive(_input(_proposal(1)), _output(existing=1, content="명제 1"))

    assert [d.reason for d in derived.drops] == [DropReason.OPERATION_INVARIANT]


def test_없는_줄을_가리키면_버린다() -> None:
    derived = _derive(_input(), _output(citations=(CitedLine(9, CitationRole.SUPPORTS),)))

    assert [d.reason for d in derived.drops] == [DropReason.UNKNOWN_LINE]


def test_같은_기존을_두_번_가리키면_둘_다_버린다() -> None:
    derived = _derive(
        _input(_proposal(1)), _output(existing=1), _output(existing=1, content="다른 내용")
    )

    assert [d.reason for d in derived.drops] == [DropReason.DUPLICATE_TARGET] * 2


def test_의미_단위_상한을_넘는_것만_버리고_뒤의_작은_것은_받는다() -> None:
    question = _proposal(1, ProposalKind.QUESTION)
    policy = replace(POLICY, max_deltas=2)
    outputs = [
        _output(answers=1, content="답 하나"),
        _output(answers=1, content="답 둘"),
        _output(answers=1, content="답 셋"),
        _output(content="독립 명제"),
    ]
    derived = derive_changes(_input(question), [(o, {}) for o in outputs], _Codec(), policy)

    assert (derived.semantic_units, [d.reason for d in derived.drops], derived.unit_limit_drop) == (
        2,
        [DropReason.SEMANTIC_UNIT_LIMIT, DropReason.SEMANTIC_UNIT_LIMIT],
        True,
    )
