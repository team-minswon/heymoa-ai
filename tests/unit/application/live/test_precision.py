"""정밀 판정: 추출된 새 결정·할 일·현안을 판정대로 남기고, 바꾸고, 버립니다."""

from typing import cast

from heymoa.application.dto.live import (
    ChangeDto,
    CitationDto,
    ClassificationResultDto,
    ModelInputDto,
)
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.classification import PrecisionJudgeSpec
from heymoa.application.services.live.precision import (
    PrecisionJudgement,
    PrecisionVerdict,
    apply_judgements,
    select_precision_items,
)
from heymoa.domain.value_objects.proposals.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

LINE = UtteranceDto(parse_tsid("0K9GVJT2C4Q2C"), 1, "제가 금요일까지 정리할게요", None)
POLICY = PrecisionJudgeSpec(
    model="openai/gpt-6-luna",
    prompt="live/precision",
    enabled=True,
    timeout_seconds=15,
    output_token_limit=512,
    max_items=2,
    judged_kinds=frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM, ProposalKind.ISSUE}),
)


def _create(ordinal: int, kind: ProposalKind = ProposalKind.DECISION) -> ChangeDto:
    return ChangeDto(
        output_ordinal=ordinal,
        operation=Operation.CREATE,
        target=None,
        kind=kind,
        content=f"명제 {ordinal}",
        citations=(CitationDto(LINE, CitationRole.SUPPORTS),),
    )


def _result(*changes: ChangeDto) -> ClassificationResultDto:
    return ClassificationResultDto(
        model_input=cast(ModelInputDto, None),
        changes=changes,
        drops=(),
        raw_delta_count=len(changes),
        semantic_unit_count=len(changes),
        raw_delta_saturated=False,
        semantic_unit_saturated=False,
        model_version="m",
        prompt_version="p",
        tokenizer_version="t",
        shortlist_version="s",
    )


def test_판정_종류의_새_명제만_고릅니다() -> None:
    result = _result(_create(1), _create(2, ProposalKind.INSIGHT))

    assert select_precision_items(result, POLICY) == (_create(1),)


def test_상한을_넘는_새_명제는_고르지_않습니다() -> None:
    result = _result(_create(1), _create(2), _create(3))

    assert select_precision_items(result, POLICY) == (_create(1), _create(2))


def test_버림_판정은_명제를_탈락으로_옮깁니다() -> None:
    result = _result(_create(1))
    judged = {1: PrecisionJudgement(PrecisionVerdict.DROP)}

    outcome = apply_judgements(result, (_create(1),), judged)

    assert [drop.reason for drop in outcome.result.drops] == [DropReason.SCREENED_PRECISION]


def test_버림_판정은_변경에서_뺍니다() -> None:
    result = _result(_create(1))
    judged = {1: PrecisionJudgement(PrecisionVerdict.DROP)}

    assert apply_judgements(result, (_create(1),), judged).result.changes == ()


def test_종류_변경_판정은_종류를_바꿉니다() -> None:
    result = _result(_create(1))
    judged = {1: PrecisionJudgement(PrecisionVerdict.RECLASSIFY, ProposalKind.ACTION_ITEM)}

    outcome = apply_judgements(result, (_create(1),), judged)

    assert outcome.result.changes[0].kind is ProposalKind.ACTION_ITEM


def test_같은_종류로의_변경은_유지로_셉니다() -> None:
    result = _result(_create(1))
    judged = {1: PrecisionJudgement(PrecisionVerdict.RECLASSIFY, ProposalKind.DECISION)}

    assert apply_judgements(result, (_create(1),), judged).kept == 1


def test_새_종류_없는_종류_변경은_종류를_바꾸지_않습니다() -> None:
    result = _result(_create(1))
    judged = {1: PrecisionJudgement(PrecisionVerdict.RECLASSIFY)}

    outcome = apply_judgements(result, (_create(1),), judged)

    assert outcome.result.changes[0].kind is ProposalKind.DECISION


def test_판정이_없는_명제는_남깁니다() -> None:
    result = _result(_create(1), _create(2))
    judged = {2: PrecisionJudgement(PrecisionVerdict.DROP)}

    outcome = apply_judgements(result, (_create(1), _create(2)), judged)

    assert outcome.result.changes == (_create(1),)


def test_판정_수를_셉니다() -> None:
    result = _result(_create(1), _create(2), _create(3))
    items = (_create(1), _create(2), _create(3))
    judged = {
        1: PrecisionJudgement(PrecisionVerdict.KEEP),
        2: PrecisionJudgement(PrecisionVerdict.RECLASSIFY, ProposalKind.ISSUE),
        3: PrecisionJudgement(PrecisionVerdict.DROP),
    }

    outcome = apply_judgements(result, items, judged)

    assert (outcome.kept, outcome.changed, outcome.dropped) == (1, 1, 1)
