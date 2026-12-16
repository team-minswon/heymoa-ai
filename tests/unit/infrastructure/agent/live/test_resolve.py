"""출력 문법을 명제로 읽는 자리와 주기 판정의 집계입니다. 변경 파생은 `test_derive_changes` 가 봅니다."""

from dataclasses import dataclass

from heymoa.application.dto.live import (
    ClassificationResultDto,
    ModelInputDto,
    ProposalDto,
    ShortlistedProposalDto,
    UtteranceDto,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.proposals.change import DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, SelectionChannel
from heymoa.infrastructure.agent.live.model_io.output import (
    CreateOutput,
    Dropped,
    EvidenceOutput,
    Parsed,
    ReferenceOutput,
    UpdateOutput,
)
from heymoa.infrastructure.agent.live.resolve import resolve_output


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


def _input(window: tuple[UtteranceDto, ...] = ()) -> ModelInputDto:
    proposal = ProposalDto(
        parse_tsid("0K9GVJT2C4Q2B"), 9, ProposalKind.DECISION, "Café", False, 1, 2
    )
    return ModelInputDto(
        window=window,
        batch=(UtteranceDto(parse_tsid("0K9GVJT2C4Q0A"), 2, "현재 배치", None),),
        proposals=(ShortlistedProposalDto(proposal, SelectionChannel.SURFACE, ()),),
    )


def _create(content: str = "새 명제", answers: int | None = None) -> CreateOutput:
    return CreateOutput(
        kind="DECISION",
        content=content,
        answers=answers,
        evidence=[EvidenceOutput(role="SUPPORTS", line=1)],
        references=[],
    )


def _update(mode: str, content: str | None) -> UpdateOutput:
    role = "RETRACTS" if mode == "CLOSE" else "SUPPORTS"
    return UpdateOutput(
        target=1,
        mode=mode,
        content=content,
        evidence=[EvidenceOutput(role=role, line=1)],
        references=[],
    )


def _resolve(parsed: Parsed) -> ClassificationResultDto:
    return resolve_output(parsed, _input(), _Versions(), _Tokenizer(), POLICY)


def test_references는_앞_맥락_번호로_읽어_REFERENCES_인용이_된다() -> None:
    window = (UtteranceDto(parse_tsid("0K9GVJT2C4Q0B"), 1, "앞 맥락", None),)
    create = CreateOutput(
        kind="DECISION",
        content="새 명제",
        answers=None,
        evidence=[EvidenceOutput(role="SUPPORTS", line=1)],
        references=[ReferenceOutput(line=1)],
    )
    result = resolve_output(
        Parsed("", (create,), (), ()), _input(window), _Versions(), _Tokenizer(), POLICY
    )

    assert [(c.utterance.sequence, c.role.value) for c in result.changes[0].citations] == [
        (2, "SUPPORTS"),
        (1, "REFERENCES"),
    ]


def test_creates는_새_명제로_읽는다() -> None:
    result = _resolve(Parsed("", (_create(),), (), ()))

    assert [c.operation for c in result.changes] == [Operation.CREATE]


def test_updates의_mode는_명제_필드로_읽는다() -> None:
    result = _resolve(Parsed("", (), (_update("REPLACE", "다른 내용"), _update("CLOSE", None)), ()))

    assert [d.reason for d in result.drops] == [DropReason.DUPLICATE_TARGET] * 2


def test_문법을_어긴_항목은_뒤_번호로_SCHEMA_INVALID다() -> None:
    malformed = Dropped(raw={"bad": True}, target=None, answers=None)
    result = _resolve(Parsed("", (_create(),), (), (malformed,)))

    assert [(d.output_ordinal, d.reason) for d in result.drops] == [(1, DropReason.SCHEMA_INVALID)]


def test_문법을_어긴_항목의_겨냥한_슬롯이_남는다() -> None:
    malformed = Dropped(raw={"target": 2}, target=2, answers=None)
    result = _resolve(Parsed("", (), (), (malformed,)))

    assert [d.target_slot for d in result.drops] == [2]


def test_빈_출력은_수와_포화가_전부_비어_있다() -> None:
    result = _resolve(Parsed("", (), (), ()))

    assert (result.changes, result.drops, result.raw_delta_count, result.partial_invalid) == (
        (),
        (),
        0,
        False,
    )


def test_전부_버려져도_낸_수와_버전은_남는다() -> None:
    malformed = Dropped(raw={}, target=None, answers=None)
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


def test_변경과_drop_의_합이_서버_상한을_넘지_않는다() -> None:
    """서버는 `deltas + drops` 합계가 7 을 넘으면 전체를 거절합니다 (`ApplyLimits.MAX_DELTAS`).

    변경 7 에 drop 을 얹어 8 로 보내면 유효한 변경 7 까지 잃습니다. 넘치는 drop 은 요청에서 뺍니다.
    """
    creates = tuple(_create(f"명제 {i}") for i in range(POLICY.max_deltas + 1))
    result = _resolve(Parsed("", creates, (), ()))

    assert (len(result.changes), len(result.drops)) == (POLICY.max_deltas, 0)
