"""모델 명제 → 원장 변경 파생. 표 한 줄에 테스트 하나입니다."""

from dataclasses import replace

import pytest
from tsidpy import TSID

from heymoa.application.dto.live import (
    CitedLineDto,
    ModelInputDto,
    ProposalDto,
    ProposalOutputDto,
    ShortlistedProposalDto,
    UtteranceDto,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.derive_changes import Derivation, derive_changes
from heymoa.domain.value_objects.proposals.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, SelectionChannel

POLICY = ClassificationPolicy()


class _Codec(TokenCodec):
    @property
    def version(self) -> str:
        return "test"

    def size_of(self, text: str) -> int:
        return len(text)

    def longest_suffix(self, text: str, budget: int) -> tuple[str, int]:
        return text[-budget:], max(0, len(text) - budget)


def _utterance(sequence: int) -> UtteranceDto:
    return UtteranceDto(TSID(sequence), sequence, f"발화 {sequence}", None)


def _proposal(
    number: int, kind: ProposalKind = ProposalKind.DECISION, closed: bool = False
) -> ProposalDto:
    return ProposalDto(TSID(100 + number), 1, kind, f"명제 {number}", closed, 1, 1)


def _input(
    *proposals: ProposalDto, window: tuple[UtteranceDto, ...] = (), lines: int = 2
) -> ModelInputDto:
    return ModelInputDto(
        window=window,
        batch=tuple(_utterance(line) for line in range(1, lines + 1)),
        proposals=tuple(ShortlistedProposalDto(p, SelectionChannel.SURFACE, ()) for p in proposals),
    )


def _output(**overrides: object) -> ProposalOutputDto:
    base = ProposalOutputDto(
        existing=None,
        kind=ProposalKind.DECISION,
        content="새 내용",
        closed=False,
        answers=None,
        citations=(CitedLineDto(1, CitationRole.SUPPORTS),),
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def _derive(model_input: ModelInputDto, *outputs: ProposalOutputDto) -> Derivation:
    return derive_changes(model_input, [(o, {}) for o in outputs], _Codec(), POLICY)


def test_기존이_없으면_CREATE다() -> None:
    derived = _derive(_input(), _output())

    assert [c.operation for c in derived.changes] == [Operation.CREATE]


def test_references는_앞_맥락_발화를_REFERENCES로_인용한다() -> None:
    derived = _derive(_input(window=(_utterance(9),)), _output(references=(1,)))

    assert [(c.utterance.sequence, c.role) for c in derived.changes[0].citations] == [
        (1, CitationRole.SUPPORTS),
        (9, CitationRole.REFERENCES),
    ]


def test_없는_앞_맥락_줄을_참조하면_UNKNOWN_LINE이다() -> None:
    derived = _derive(_input(), _output(references=(1,)))

    assert [d.reason for d in derived.drops] == [DropReason.UNKNOWN_LINE]


def test_인용_합계가_상한을_넘으면_references를_뒤에서부터_자르고_명제는_남긴다() -> None:
    window = (_utterance(7), _utterance(8), _utterance(9))
    evidence = tuple(CitedLineDto(line, CitationRole.SUPPORTS) for line in (1, 2))
    derived = _derive(_input(window=window), _output(citations=evidence, references=(1, 2, 3)))

    change = derived.changes[0]
    assert (
        [c.utterance.sequence for c in change.citations],
        derived.trimmed_references,
    ) == ([1, 2, 7], 2)


def test_기존과_내용이_있고_REFUTES가_없으면_AMEND다() -> None:
    derived = _derive(_input(_proposal(1)), _output(existing=1))

    assert derived.changes[0].operation is Operation.AMEND


def test_REFUTES만_낸_CORRECT는_INVALID_EVIDENCE_ROLE로_버린다() -> None:
    """SUPPORTS 를 대신 채워 주지 않습니다. 근거는 모델이 냅니다."""
    derived = _derive(
        _input(_proposal(1)),
        _output(existing=1, citations=(CitedLineDto(2, CitationRole.REFUTES),)),
    )

    assert [d.reason for d in derived.drops] == [DropReason.INVALID_EVIDENCE_ROLE]


def test_REFUTES와_SUPPORTS를_같은_줄에_낸_CORRECT는_그대로_실린다() -> None:
    derived = _derive(
        _input(_proposal(1)),
        _output(
            existing=1,
            citations=(
                CitedLineDto(2, CitationRole.SUPPORTS),
                CitedLineDto(2, CitationRole.REFUTES),
            ),
        ),
    )

    change = derived.changes[0]
    assert (change.operation, [c.role for c in change.citations]) == (
        Operation.CORRECT,
        [CitationRole.SUPPORTS, CitationRole.REFUTES],
    )


def test_닫힘이면_RETRACT다() -> None:
    derived = _derive(
        _input(_proposal(1)),
        _output(
            existing=1,
            content=None,
            closed=True,
            citations=(CitedLineDto(1, CitationRole.RETRACTS),),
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


def test_버린_수정은_겨냥한_슬롯을_남긴다() -> None:
    """슬롯이 없으면 기록에서 "지목했다가 버려졌다" 를 "새로 만들려다 버려졌다" 와 못 가릅니다."""
    derived = _derive(_input(_proposal(1)), _output(existing=1, content="명제 1"))

    assert [d.target_slot for d in derived.drops] == [1]


def test_없는_줄을_가리키면_버린다() -> None:
    derived = _derive(_input(), _output(citations=(CitedLineDto(9, CitationRole.SUPPORTS),)))

    assert [d.reason for d in derived.drops] == [DropReason.UNKNOWN_LINE]


def test_같은_기존을_두_번_가리키면_둘_다_버린다() -> None:
    derived = _derive(
        _input(_proposal(1)), _output(existing=1), _output(existing=1, content="다른 내용")
    )

    assert [d.reason for d in derived.drops] == [DropReason.DUPLICATE_TARGET] * 2


def test_예산에_안_드는_답_묶음은_통째로_버리고_뒤의_작은_것은_받는다() -> None:
    """답 둘만 받아 질문을 닫으면 셋째 답을 다음 주기에 되살릴 길이 없습니다."""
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
        1,
        [DropReason.SEMANTIC_UNIT_LIMIT] * 3,
        True,
    )


def test_같은_질문을_답과_수정이_같이_겨냥하면_둘_다_버린다() -> None:
    """서버는 같은 대상을 두 변경이 겨냥하면 apply 전체를 거절합니다."""
    question = _proposal(1, ProposalKind.QUESTION)
    derived = _derive(
        _input(question),
        _output(answers=1, content="답"),
        _output(existing=1, content="질문 표현 수정"),
    )

    assert (derived.changes, [d.reason for d in derived.drops]) == (
        (),
        [DropReason.DUPLICATE_TARGET, DropReason.DUPLICATE_TARGET],
    )


def test_같은_질문의_답이_셋을_넘으면_전부_버린다() -> None:
    """서버 계약의 `results` 는 1~3 입니다. 넷을 보내면 apply 전체가 거절됩니다."""
    question = _proposal(1, ProposalKind.QUESTION)
    derived = _derive(_input(question), *[_output(answers=1, content=f"답 {i}") for i in range(4)])

    assert (derived.changes, [d.reason for d in derived.drops]) == (
        (),
        [DropReason.OPERATION_INVARIANT] * 4,
    )


def test_답_하나가_탈락하면_그_질문의_답_전부를_버린다() -> None:
    """일부 답만으로 질문을 닫으면 나머지 답을 다음 주기에 되살릴 길이 없습니다."""
    question = _proposal(1, ProposalKind.QUESTION)
    derived = _derive(
        _input(question),
        _output(answers=1, content="답 1"),
        _output(answers=1, content="답 2", citations=(CitedLineDto(1, CitationRole.REFUTES),)),
    )

    assert (derived.changes, [d.reason for d in derived.drops]) == (
        (),
        [DropReason.INVALID_EVIDENCE_ROLE, DropReason.INVALID_EVIDENCE_ROLE],
    )


def test_근거가_상한을_채우면_references는_전부_잘린다() -> None:
    window = (_utterance(7), _utterance(8), _utterance(9))
    evidence = tuple(CitedLineDto(line, CitationRole.SUPPORTS) for line in (1, 2, 3))
    derived = _derive(
        _input(window=window, lines=3), _output(citations=evidence, references=(1, 2, 3))
    )

    roles = [c.role for c in derived.changes[0].citations]
    assert (roles.count(CitationRole.REFERENCES), derived.trimmed_references) == (0, 3)


def test_같은_앞_맥락_줄을_두_번_참조하면_하나로_실린다() -> None:
    """서버는 같은 발화를 두 번 인용하면 run 전체를 거절합니다."""
    derived = _derive(_input(window=(_utterance(9),)), _output(references=(1, 1)))

    assert (len(derived.changes[0].citations), derived.trimmed_references) == (2, 0)


def test_RESOLVE의_답에서도_인용_합계_상한이_적용된다() -> None:
    """자르지 않으면 답 하나가 인용 넷이 되어 그 질문의 답 전부가 버려집니다."""
    question = _proposal(1, ProposalKind.QUESTION)
    evidence = tuple(CitedLineDto(line, CitationRole.SUPPORTS) for line in (1, 2, 3))
    derived = _derive(
        _input(question, window=(_utterance(9),), lines=3),
        _output(answers=1, content="답", citations=evidence, references=(1,)),
    )

    results = derived.changes[0].results
    assert (len(results[0].citations), derived.trimmed_references) == (3, 1)


def test_문두의_발화자_자리표시_주어는_벗긴다() -> None:
    derived = _derive(
        _input(),
        _output(
            kind=ProposalKind.ACTION_ITEM, content="발화자는 Redis 설정 PR을 오늘 오후에 올린다."
        ),
        _output(kind=ProposalKind.ISSUE, content="화자 B가 console 권한이 없다."),
    )

    assert [c.content for c in derived.changes] == [
        "Redis 설정 PR을 오늘 오후에 올린다.",
        "console 권한이 없다.",
    ]


def test_두_자리_화자_번호의_자리표시_주어도_벗긴다() -> None:
    derived = _derive(
        _input(), _output(kind=ProposalKind.ACTION_ITEM, content="Speaker 12 will send the deck.")
    )

    assert [c.content for c in derived.changes] == ["Will send the deck."]


def test_영어_자리표시_주어를_벗기고_동사를_문장_머리로_올린다() -> None:
    derived = _derive(
        _input(), _output(kind=ProposalKind.ACTION_ITEM, content="Speaker A will send the deck.")
    )

    assert [c.content for c in derived.changes] == ["Will send the deck."]


@pytest.mark.parametrize(
    "content", ["The speaker volume is too low.", "Speaker A's laptop has no console access."]
)
def test_영어_기기_이름과_소유격은_주어로_보지_않는다(content: str) -> None:
    derived = _derive(_input(), _output(kind=ProposalKind.ISSUE, content=content))

    assert [c.content for c in derived.changes] == [content]


def test_한국어_자리표시를_벗긴_뒤_영문_첫_글자를_올리지_않는다() -> None:
    derived = _derive(
        _input(), _output(kind=ProposalKind.ACTION_ITEM, content="발화자는 api 문서를 올린다.")
    )

    assert [c.content for c in derived.changes] == ["api 문서를 올린다."]


def test_실명_주어와_문장_안의_담당자는_그대로_둔다() -> None:
    derived = _derive(
        _input(),
        _output(kind=ProposalKind.ACTION_ITEM, content="현우님은 금요일까지 QA를 한다."),
        _output(kind=ProposalKind.QUESTION, content="담당자는 누구인가요?"),
    )

    assert [c.content for c in derived.changes] == [
        "현우님은 금요일까지 QA를 한다.",
        "담당자는 누구인가요?",
    ]


def test_자리표시만_벗기면_기존과_같은_수정은_버린다() -> None:
    derived = _derive(_input(_proposal(1)), _output(existing=1, content="발화자는 명제 1"))

    assert [d.reason for d in derived.drops] == [DropReason.OPERATION_INVARIANT]
