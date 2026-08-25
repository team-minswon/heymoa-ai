import pytest

from tests.evaluation.live_context.loading import (
    CaseIdentity,
    Split,
    validate_meeting_disjoint,
)
from tests.evaluation.live_context.matching import (
    ActualUnit,
    ExpectedUnit,
    QuestionAnswerSet,
    SampleStatus,
    Support,
    match_units,
)


def test_같은_회의의_case는_같은_split에만_속한다() -> None:
    cases = (
        CaseIdentity("meeting-1", Split.TRAIN),
        CaseIdentity("meeting-1", Split.DEV),
    )

    with pytest.raises(ValueError, match="meeting-disjoint split"):
        validate_meeting_disjoint(cases)


def test_같은_회의의_여러_case는_같은_split에서_허용한다() -> None:
    cases = (
        CaseIdentity("meeting-1", Split.TEST),
        CaseIdentity("meeting-1", Split.TEST),
    )

    assert validate_meeting_disjoint(cases) == cases


def expected(
    unit_id: str,
    *,
    support: Support = Support.SUPPORTED,
    operation: str | None = "CREATE",
    kind: str | None = "ISSUE",
    lines: tuple[int, ...] = (1,),
    content_any: tuple[tuple[str, ...], ...] = (),
    forbidden_operations: frozenset[str] = frozenset(),
    forbidden_kinds: frozenset[str] = frozenset(),
    target_ordinal: int | None = None,
) -> ExpectedUnit:
    return ExpectedUnit(
        unit_id=unit_id,
        support=support,
        evidence_lines=frozenset(lines),
        expected_operation=operation,
        expected_kind=kind,
        content_any=content_any,
        forbidden_operations=forbidden_operations,
        forbidden_kinds=forbidden_kinds,
        expected_target_ordinal=target_ordinal,
    )


def actual(
    content: str,
    *,
    operation: str = "CREATE",
    kind: str | None = "ISSUE",
    lines: tuple[int, ...] = (1,),
    target_ordinal: int | None = None,
) -> ActualUnit:
    return ActualUnit(
        operation=operation,
        kind=kind,
        evidence_lines=frozenset(lines),
        content=content,
        target_ordinal=target_ordinal,
    )


def test_eligible_edge는_탐욕이_아닌_최대_매칭으로_고른다() -> None:
    units = (
        expected("flexible"),
        expected("specific", content_any=(("결제",),)),
    )
    emitted = (actual("결제 심사"), actual("배송 지연"))

    report = match_units(units, emitted)

    assert report.matched_supported_units == 2
    assert report.supported_recall == 1.0


def test_actual_하나는_expected_둘에_중복_매칭하지_않는다() -> None:
    units = (expected("first"), expected("second"))

    report = match_units(units, (actual("결제 심사"),))

    assert report.matched_supported_units == 1
    assert report.supported_recall == 0.5


def test_mixed_unsupported와_supported는_supported_delta를_보존한다() -> None:
    units = (
        expected(
            "dissent",
            support=Support.UNSUPPORTED_V1,
            operation=None,
            kind=None,
            lines=(4,),
            forbidden_operations=frozenset({"CORRECT", "RETRACT"}),
        ),
        expected("issue", lines=(4,), content_any=(("결제",), ("심사",))),
    )

    report = match_units(units, (actual("결제 심사가 끝나지 않았다", lines=(4,)),))

    assert report.supported_recall == 1.0
    assert report.wrong_kind_absorptions == 0
    assert report.forbidden_operation_violations == 0


def test_duplicate_actual은_expected_하나에_한_번만_매칭한다() -> None:
    emitted = (actual("결제 심사"), actual("결제 심사"))

    report = match_units((expected("issue"),), emitted)

    assert report.matched_supported_units == 1
    assert report.unmatched_actual_units == 1


def test_unmatched_actual의_forbidden_kind는_wrong_kind_absorption이다() -> None:
    units = (
        expected(
            "risk",
            support=Support.UNSUPPORTED_V1,
            operation=None,
            kind=None,
            forbidden_kinds=frozenset({"ISSUE"}),
        ),
    )

    report = match_units(units, (actual("아직 발생하지 않은 위험"),))

    assert report.wrong_kind_absorptions == 1
    assert report.wrong_kind_absorption == 1.0


def test_분모가_0이면_0점이_아니라_insufficient_sample이다() -> None:
    report = match_units((), ())

    assert report.supported_recall is SampleStatus.INSUFFICIENT_SAMPLE
    assert report.wrong_kind_absorption is SampleStatus.INSUFFICIENT_SAMPLE
    assert report.false_question_closure_rate is SampleStatus.INSUFFICIENT_SAMPLE
    assert report.answerable_question_resolution_recall is SampleStatus.INSUFFICIENT_SAMPLE


def test_일부_kind만_resolve하면_false_question_closure다() -> None:
    question = QuestionAnswerSet(
        target_ordinal=7,
        required_results=tuple(
            expected(
                kind,
                operation="RESOLVE",
                kind=kind,
                content_any=((kind,),),
                target_ordinal=7,
            )
            for kind in ("ISSUE", "AGENDA", "DECISION", "ACTION_ITEM")
        ),
    )
    emitted = tuple(
        actual(kind, operation="RESOLVE", kind=kind, target_ordinal=7)
        for kind in ("ISSUE", "AGENDA", "DECISION")
    )

    report = match_units((), emitted, question_answer_sets=(question,))

    assert report.false_question_closures == 1
    assert report.false_question_closure_rate == 1.0
    assert report.answerable_question_resolution_recall == 0.0


def test_resolve_result의_evidence가_틀리면_false_closure다() -> None:
    required = expected(
        "payment",
        operation="RESOLVE",
        kind="ISSUE",
        lines=(2,),
        content_any=(("결제",),),
        target_ordinal=7,
    )
    question = QuestionAnswerSet(target_ordinal=7, required_results=(required,))
    emitted = (
        actual(
            "결제 심사가 끝나지 않았다",
            operation="RESOLVE",
            lines=(3,),
            target_ordinal=7,
        ),
    )

    report = match_units((), emitted, question_answer_sets=(question,))

    assert report.false_question_closures == 1
    assert report.answerable_question_resolution_recall == 0.0


def test_resolve_result의_content가_틀리면_false_closure다() -> None:
    required = expected(
        "payment",
        operation="RESOLVE",
        kind="ISSUE",
        content_any=(("결제",),),
        target_ordinal=7,
    )
    question = QuestionAnswerSet(target_ordinal=7, required_results=(required,))
    emitted = (actual("배송 지연", operation="RESOLVE", target_ordinal=7),)

    report = match_units((), emitted, question_answer_sets=(question,))

    assert report.false_question_closures == 1
    assert report.answerable_question_resolution_recall == 0.0


def test_같은_kind의_필수_답_둘을_actual_하나로_닫지_않는다() -> None:
    required = (
        expected(
            "payment",
            operation="RESOLVE",
            kind="ISSUE",
            content_any=(("결제",),),
            target_ordinal=7,
        ),
        expected(
            "security",
            operation="RESOLVE",
            kind="ISSUE",
            content_any=(("보안",),),
            target_ordinal=7,
        ),
    )
    question = QuestionAnswerSet(target_ordinal=7, required_results=required)
    emitted = (actual("결제와 보안 문제", operation="RESOLVE", target_ordinal=7),)

    report = match_units((), emitted, question_answer_sets=(question,))

    assert report.false_question_closures == 1
    assert report.answerable_question_resolution_recall == 0.0


def test_같은_kind의_필수_답도_각각_매칭되면_완전히_resolve한다() -> None:
    required = (
        expected(
            "payment",
            operation="RESOLVE",
            kind="ISSUE",
            content_any=(("결제",),),
            target_ordinal=7,
        ),
        expected(
            "security",
            operation="RESOLVE",
            kind="ISSUE",
            content_any=(("보안",),),
            target_ordinal=7,
        ),
    )
    question = QuestionAnswerSet(target_ordinal=7, required_results=required)
    emitted = (
        actual("결제 문제", operation="RESOLVE", target_ordinal=7),
        actual("보안 문제", operation="RESOLVE", target_ordinal=7),
    )

    report = match_units((), emitted, question_answer_sets=(question,))

    assert report.false_question_closures == 0
    assert report.answerable_question_resolution_recall == 1.0


def test_필수_답이_빈_question_answer_set은_거부한다() -> None:
    with pytest.raises(ValueError, match="필수 답"):
        QuestionAnswerSet(target_ordinal=7, required_results=())


def test_capacity_miss도_supported_recall_분모에_남는다() -> None:
    units = (expected("missed"),)

    report = match_units(units, (), raw_delta_saturated=True)

    assert report.capacity_misses == 1
    assert report.supported_units == 1
    assert report.supported_recall == 0.0


def test_output이_포화돼도_매칭된_unit은_capacity_miss가_아니다() -> None:
    units = (expected("matched"),)

    report = match_units(
        units,
        (actual("확인된 문제"),),
        semantic_unit_saturated=True,
    )

    assert report.capacity_misses == 0
    assert report.supported_recall == 1.0


def test_output이_포화되지_않은_누락은_capacity_miss가_아니다() -> None:
    report = match_units((expected("omitted"),), ())

    assert report.capacity_misses == 0
    assert report.supported_recall == 0.0
