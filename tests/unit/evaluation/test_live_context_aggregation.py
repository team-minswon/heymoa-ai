from dataclasses import replace

import pytest

from tests.evaluation.live_context.matching import ExpectedUnit, Support
from tests.evaluation.live_context.quality import (
    CaseEvaluation,
    QualityGateError,
    evaluate_quality,
    require_quality,
)
from tests.unit.evaluation.live_context_quality_fixtures import (
    evaluation,
    meeting_types,
    protocol,
)


def test_quality_gate는_kind와_meeting_type과_phenomenon을_각각_집계한다() -> None:
    evaluations = tuple(
        evaluation(meeting_type_index * 10 + session_index, meeting_type)
        for meeting_type_index, meeting_type in enumerate(meeting_types())
        for session_index in range(1, 11)
    )

    report = evaluate_quality(evaluations, protocol(minimum=1))

    assert report.supported_recall == 1.0
    assert report.kind_slices["ISSUE"].precision == 1.0
    assert report.meeting_type_slices["BRAINSTORMING"].sessions == 10
    assert report.phenomenon_slices["DISSENT"].positives >= 30
    assert report.phenomenon_slices["DISSENT"].meeting_types == 6
    require_quality(report)


def test_quality_gate는_capacity_miss와_표본부족을_통과시키지_않는다() -> None:
    evaluated = evaluation(1, "BRAINSTORMING", emitted=False, saturated=True)

    report = evaluate_quality((evaluated,), protocol(minimum=2))

    assert report.capacity_misses == 8
    assert any("supported recall" in failure for failure in report.failures)
    assert any("INSUFFICIENT_SAMPLE" in failure for failure in report.failures)
    with pytest.raises(QualityGateError):
        require_quality(report)


def test_split_report의_case수로_전체_corpus_coverage를_다시_요구하지_않는다() -> None:
    evaluations = tuple(evaluation(1, "BRAINSTORMING") for _ in range(10))

    report = evaluate_quality(evaluations, protocol(minimum=1))

    assert report.meeting_type_slices["BRAINSTORMING"].sessions == 1
    assert not [failure for failure in report.failures if "meeting coverage" in failure]


def test_expected_kind가_없는_case의_false_positive도_kind_precision_분모에_남는다() -> None:
    expected_case = evaluation(1, "BRAINSTORMING")
    false_positive_case = evaluation(2, "BRAINSTORMING")
    without_issue = tuple(
        unit for unit in false_positive_case.case.expected_units if unit.expected_kind != "ISSUE"
    )
    false_positive_case = replace(
        false_positive_case,
        case=replace(
            false_positive_case.case,
            expected_units=without_issue,
            question_answer_sets=(),
        ),
    )

    report = evaluate_quality((expected_case, false_positive_case), protocol(minimum=1))

    assert report.kind_slices["ISSUE"].matched == 2
    assert report.kind_slices["ISSUE"].emitted == 4
    assert report.kind_slices["ISSUE"].precision == 0.5


def test_question_required_result도_supported_recall_분모에_한_번_남는다() -> None:
    evaluated = evaluation(1, "BRAINSTORMING")
    answer_id = evaluated.case.question_answer_sets[0].required_results[0].unit_id
    without_duplicate = tuple(
        unit for unit in evaluated.case.expected_units if unit.unit_id != answer_id
    )
    without_answer_output = tuple(
        unit for unit in evaluated.actual_units if unit.operation != "RESOLVE"
    )
    evaluated = replace(
        evaluated,
        case=replace(evaluated.case, expected_units=without_duplicate),
        actual_units=without_answer_output,
    )

    report = evaluate_quality((evaluated,), protocol(minimum=1))

    assert report.supported_recall == 7 / 8


def test_semantic_unit과_question_required_result의_같은_unit_id는_한_번만_센다() -> None:
    evaluated = evaluation(1, "BRAINSTORMING")
    without_answer_output = tuple(
        unit for unit in evaluated.actual_units if unit.operation != "RESOLVE"
    )

    report = evaluate_quality(
        (replace(evaluated, actual_units=without_answer_output),),
        protocol(minimum=1),
    )

    assert report.supported_recall == 7 / 8


def test_v2_entry는_전체가_5퍼센트_미만이어도_회의유형_10퍼센트로_판정한다() -> None:
    evaluations = tuple(
        evaluation(meeting_type_index * 10 + session_index, meeting_type)
        for meeting_type_index, meeting_type in enumerate(meeting_types())
        for session_index in range(1, 11)
    )
    diluted = tuple(_dilute_non_brainstorming(item) for item in evaluations)

    report = evaluate_quality(
        diluted[:10],
        protocol(minimum=1),
        corpus_cases=tuple(item.case for item in diluted),
    )

    overall = report.v2_entry.overall_prevalence
    brainstorming = report.v2_entry.meeting_type_prevalence["BRAINSTORMING"]
    assert isinstance(overall, float) and overall < 0.05
    assert isinstance(brainstorming, float) and brainstorming >= 0.10
    assert report.v2_entry.eligible is True


def _dilute_non_brainstorming(item: CaseEvaluation) -> CaseEvaluation:
    if item.case.meeting_type == "BRAINSTORMING":
        return item
    extras = tuple(
        ExpectedUnit(
            unit_id=f"dilution-{item.case.case_id}-{index}",
            support=Support.SUPPORTED,
            evidence_lines=frozenset({1}),
        )
        for index in range(150)
    )
    return replace(
        item, case=replace(item.case, expected_units=(*item.case.expected_units, *extras))
    )


def test_quality_gate는_금지된_operation_출력을_통과시키지_않는다() -> None:
    healthy = tuple(
        evaluation(meeting_type_index * 10 + session_index, meeting_type)
        for meeting_type_index, meeting_type in enumerate(meeting_types())
        for session_index in range(1, 11)
    )
    violating = _forbids_resolve(evaluation(999, "BRAINSTORMING"))

    report = evaluate_quality((*healthy, violating), protocol(minimum=1))

    assert any("forbidden operation=1" in failure for failure in report.failures)


def _forbids_resolve(evaluated: CaseEvaluation) -> CaseEvaluation:
    """RESOLVE를 금지한 답변 불가능 Question 하나로 바꿉니다."""
    forbidding = ExpectedUnit(
        unit_id="unanswerable-999",
        support=Support.UNSUPPORTED_V1,
        evidence_lines=frozenset({8}),
        forbidden_operations=frozenset({"RESOLVE"}),
        phenomenon="DISSENT",
    )
    others = tuple(
        unit for unit in evaluated.case.expected_units if unit.expected_operation != "RESOLVE"
    )
    return replace(
        evaluated,
        case=replace(
            evaluated.case,
            expected_units=(*others, forbidding),
            question_answer_sets=(),
        ),
    )
