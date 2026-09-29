from dataclasses import replace

from tsidpy import TSID

from heymoa.application.dto.live import (
    CandidateVerdict,
    DraftQualifier,
    DraftUnit,
    ModelInput,
    Proposal,
    SemanticTransition,
    ShortlistedProposal,
    Utterance,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.candidate_changes import (
    CandidateCompilation,
    compile_candidate_changes,
)
from heymoa.domain.value_objects.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind, SelectionChannel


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


def _proposal(number: int, kind: ProposalKind = ProposalKind.DECISION) -> Proposal:
    return Proposal(TSID(100 + number), 3, kind, f"명제 {number}", False, 1, 1)


def _input(*proposals: Proposal) -> ModelInput:
    return ModelInput(
        window=(_utterance(9), _utterance(10)),
        batch=(_utterance(1), _utterance(2)),
        proposals=tuple(ShortlistedProposal(p, SelectionChannel.SURFACE, ()) for p in proposals),
    )


def _draft(ordinal: int, **values: object) -> DraftUnit:
    draft = DraftUnit(
        ordinal=ordinal,
        cluster=1,
        verdict=CandidateVerdict.ACCEPT,
        reason=None,
        kind=ProposalKind.DECISION,
        content=f"새 명제 {ordinal}",
        qualifier=DraftQualifier(None, None, None, None, None, None, None),
        evidence=((ordinal, CitationRole.SUPPORTS),),
        references=(),
    )
    return replace(draft, **values)  # type: ignore[arg-type]


def _transition(ordinal: int, **values: object) -> SemanticTransition:
    transition = SemanticTransition(ordinal, ordinal, (ordinal,), Operation.CREATE, None, None)
    return replace(transition, **values)  # type: ignore[arg-type]


def _compile(
    model_input: ModelInput,
    drafts: tuple[DraftUnit, ...],
    transitions: tuple[SemanticTransition, ...],
) -> CandidateCompilation:
    return compile_candidate_changes(
        model_input,
        drafts,
        tuple((item, {"result": item.result}) for item in transitions),
        _Codec(),
        ClassificationPolicy(),
    )


def test_CREATE는_result_draft의_내용과_근거로_compile한다() -> None:
    compiled = _compile(_input(), (_draft(1),), (_transition(1),))

    assert (compiled.changes[0].operation, compiled.changes[0].content) == (
        Operation.CREATE,
        "새 명제 1",
    )


def test_수렴은_여러_draft의_근거를_하나의_result에_모은다() -> None:
    transition = _transition(1, drafts=(1, 2))
    compiled = _compile(
        _input(),
        (_draft(1), _draft(2, content="새 명제 1")),
        (transition,),
    )

    assert [citation.utterance.sequence for citation in compiled.changes[0].citations] == [1, 2]


def test_수렴_draft의_내용이_다르면_group을_버린다() -> None:
    transition = _transition(1, drafts=(1, 2))
    compiled = _compile(_input(), (_draft(1), _draft(2)), (transition,))

    assert [item.reason for item in compiled.drops] == [DropReason.OPERATION_INVARIANT]


def test_revision이_틀린_group만_버리고_독립_group은_유지한다() -> None:
    invalid = _transition(
        1,
        operation=Operation.CORRECT,
        target=1,
        expected_target_revision=2,
    )
    compiled = _compile(_input(_proposal(1)), (_draft(1), _draft(2)), (invalid, _transition(2)))

    assert (
        [item.operation for item in compiled.changes],
        [item.reason for item in compiled.drops],
    ) == (
        [Operation.CREATE],
        [DropReason.INVALID_TARGET_REVISION],
    )


def test_서로_다른_group이_같은_target을_바꾸면_둘_다_버린다() -> None:
    transitions = tuple(
        _transition(
            ordinal,
            operation=Operation.CORRECT,
            target=1,
            expected_target_revision=3,
        )
        for ordinal in (1, 2)
    )
    compiled = _compile(_input(_proposal(1)), (_draft(1), _draft(2)), transitions)

    assert [item.reason for item in compiled.drops] == [
        DropReason.DUPLICATE_TARGET,
        DropReason.DUPLICATE_TARGET,
    ]


def test_RESOLVE는_같은_group의_답을_원자적으로_묶는다() -> None:
    question = _proposal(1, ProposalKind.QUESTION)
    transitions = (
        _transition(
            1,
            group=7,
            operation=Operation.RESOLVE,
            target=1,
            expected_target_revision=3,
        ),
        _transition(
            2,
            group=7,
            operation=Operation.RESOLVE,
            target=1,
            expected_target_revision=3,
        ),
    )
    compiled = _compile(_input(question), (_draft(1), _draft(2)), transitions)

    assert [result.content for result in compiled.changes[0].results] == ["새 명제 1", "새 명제 2"]


def test_필수_근거가_인용_상한을_넘으면_group을_버린다() -> None:
    transition = _transition(1, drafts=(1, 2))
    drafts = (
        _draft(1, evidence=((1, CitationRole.SUPPORTS),), references=(1,)),
        _draft(
            2,
            content="새 명제 1",
            evidence=((2, CitationRole.SUPPORTS),),
            references=(2,),
        ),
    )
    compiled = _compile(_input(), drafts, (transition,))

    assert [item.reason for item in compiled.drops] == [DropReason.INVALID_EVIDENCE_ROLE]
