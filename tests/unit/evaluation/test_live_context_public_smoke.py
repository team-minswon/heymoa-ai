from heymoa.application.dto.live_context import validate_snapshot
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.evaluation.live_context.public_smoke import (
    SMOKE_CASE_NAMES,
    load_public_smoke_cases,
)


def test_public_smoke는_핵심_다섯_동작만_고정합니다() -> None:
    cases = load_public_smoke_cases()

    assert (
        tuple(case.name for case in cases)
        == SMOKE_CASE_NAMES
        == (
            "dissent_and_issue_are_separate_units",
            "omitted_subject",
            "retraction",
            "question_resolution",
            "bare_backchannel",
        )
    )
    assert tuple(
        tuple(unit.expected_operation for unit in case.expected_units) for case in cases
    ) == (("CREATE",), ("CORRECT",), ("RETRACT",), ("RESOLVE",), ())
    assert cases[-1].require_empty


def test_public_smoke_snapshot과_기대값은_실제_classifier_입력으로_유효합니다() -> None:
    cases = load_public_smoke_cases()

    for case in cases:
        validate_snapshot(case.snapshot, TiktokenCodec())
    assert cases[0].expected_units[0].content_any == (("runbook",),)
    assert cases[1].expected_units[0].expected_target_ordinal == 1
    assert cases[2].expected_units[0].evidence_lines == frozenset({2})
    assert cases[3].question_answer_sets[0].target_ordinal == 2
