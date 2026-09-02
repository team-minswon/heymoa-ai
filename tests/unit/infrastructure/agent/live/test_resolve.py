"""출력 문법을 명제로 읽는 자리와 주기 판정의 집계입니다. 변경 파생은 `test_derive_changes` 가 봅니다."""

from dataclasses import dataclass

from heymoa.application.dto.live import ModelInput, Proposal, ShortlistedProposal, Utterance
from heymoa.application.dto.live_context import ClassificationResult
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    DropReason,
    Operation,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.contract.output import (
    Create,
    Dropped,
    Evidence,
    Parsed,
    Update,
)
from heymoa.infrastructure.agent.live.reading.resolve import resolve


@dataclass(frozen=True)
class _Versions:
    model_version: str = "model-v1"
    prompt_version: str = "prompt-v1"
    tokenizer_version: str = "tokenizer-v1"
    shortlist_version: str = "v1"


class _Tokenizer(TokenCodec):
    @property
    def version(self) -> str:
        return "tokenizer-v1"

    def size_of(self, text: str) -> int:
        return len(text)

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        return text[-limit:], max(0, len(text) - limit)


POLICY = ClassificationPolicy()


def _input() -> ModelInput:
    proposal = Proposal(parse_tsid("0K9GVJT2C4Q2B"), 9, CandidateKind.DECISION, "Café", False, 1, 2)
    return ModelInput(
        window=(),
        batch=(Utterance(parse_tsid("0K9GVJT2C4Q0A"), 2, "현재 배치", None),),
        proposals=(ShortlistedProposal(proposal, SelectionChannel.SURFACE, ()),),
    )


def _create(content: str = "새 명제", answers: int | None = None) -> Create:
    return Create(
        kind="DECISION",
        content=content,
        answers=answers,
        evidence=[Evidence(role="SUPPORTS", line=1)],
    )


def _update(mode: str, content: str | None) -> Update:
    role = "RETRACTS" if mode == "CLOSE" else "SUPPORTS"
    return Update(target=1, mode=mode, content=content, evidence=[Evidence(role=role, line=1)])  # type: ignore[arg-type]


def _resolve(parsed: Parsed) -> ClassificationResult:
    return resolve(parsed, _input(), _Versions(), _Tokenizer(), POLICY)


def test_creates는_새_명제로_읽는다() -> None:
    result = _resolve(Parsed("", (_create(),), (), ()))

    assert [c.operation for c in result.changes] == [Operation.CREATE]


def test_updates의_mode는_명제_필드로_읽는다() -> None:
    result = _resolve(Parsed("", (), (_update("REPLACE", "다른 내용"), _update("CLOSE", None)), ()))

    assert [d.reason for d in result.drops] == [DropReason.DUPLICATE_TARGET] * 2


def test_문법을_어긴_항목은_뒤_번호로_SCHEMA_INVALID다() -> None:
    malformed = Dropped(lane="creates", index=0, raw={"bad": True}, target=None, answers=None)
    result = _resolve(Parsed("", (_create(),), (), (malformed,)))

    assert [(d.output_ordinal, d.reason) for d in result.drops] == [(1, DropReason.SCHEMA_INVALID)]


def test_빈_출력은_수와_포화가_전부_비어_있다() -> None:
    result = _resolve(Parsed("", (), (), ()))

    assert (result.changes, result.drops, result.raw_delta_count, result.partial_invalid) == (
        (),
        (),
        0,
        False,
    )


def test_전부_버려져도_낸_수와_버전은_남는다() -> None:
    malformed = Dropped(lane="creates", index=0, raw={}, target=None, answers=None)
    result = _resolve(Parsed("생각", (), (), (malformed,)))

    assert (result.raw_delta_count, result.model_version, result.analysis) == (
        1,
        "model-v1",
        "생각",
    )


def test_의미_단위가_상한이면_포화다() -> None:
    creates = tuple(_create(f"명제 {i}") for i in range(POLICY.max_deltas))
    result = _resolve(Parsed("", creates, (), ()))

    assert (result.semantic_unit_count, result.semantic_unit_saturated) == (POLICY.max_deltas, True)
