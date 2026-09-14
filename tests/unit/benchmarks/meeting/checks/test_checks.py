"""산출 자체가 지켜야 하는 규칙입니다. 기대값 없이 입력만 보고 판정합니다."""

from typing import Any

from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.checks import MeetingRule, check_outputs
from tests.unit.benchmarks.meeting.checks.rows import (
    ACTION,
    CASE,
    DECISION,
    OUTSIDE,
    evaluation,
    failed,
    relation,
    row,
    summary,
    verdict_of,
)


def _checks(given: dict[str, Any]) -> tuple[RuleCheck, ...]:
    return check_outputs(given, CASE.inputs)


def test_종류가_받는_끝점이면_통과한다() -> None:
    checks = _checks(row([relation()]))
    assert verdict_of(checks, MeetingRule.KIND_ACCEPTS, "relation-1") is Verdict.SATISFIED


def test_종류가_안_받는_방향이면_위반이다() -> None:
    checks = _checks(row([relation(ACTION, DECISION)]))
    assert verdict_of(checks, MeetingRule.KIND_ACCEPTS, "relation-1") is Verdict.VIOLATION


def test_지금과_다른_정의_버전이면_위반이다() -> None:
    checks = _checks(row([relation(definition_version=0)]))
    assert verdict_of(checks, MeetingRule.KIND_ACCEPTS, "relation-1") is Verdict.VIOLATION


def test_끝점이_입력에_없으면_종류_규칙은_미적용이다() -> None:
    checks = _checks(row([relation(target=OUTSIDE)]))
    assert verdict_of(checks, MeetingRule.KIND_ACCEPTS, "relation-1") is Verdict.NOT_APPLIED


def test_인용이_입력_발화_안이면_통과한다() -> None:
    checks = _checks(row([relation()]))
    assert verdict_of(checks, MeetingRule.CITATIONS_IN_INPUT, "relation-1") is Verdict.SATISFIED


def test_입력_밖_발화를_인용하면_위반이다() -> None:
    checks = _checks(row([relation(citations=(OUTSIDE,))]))
    assert verdict_of(checks, MeetingRule.CITATIONS_IN_INPUT, "relation-1") is Verdict.VIOLATION


def test_평가_관찰도_입력_밖_인용이면_위반이다() -> None:
    checks = _checks(row(evaluation_result=evaluation(citations=(OUTSIDE,))))
    assert verdict_of(checks, MeetingRule.CITATIONS_IN_INPUT, "observation-1") is Verdict.VIOLATION


def test_인용_없는_PROPOSED_관계는_위반이다() -> None:
    checks = _checks(row([relation(citations=())]))
    assert verdict_of(checks, MeetingRule.PROPOSED_HAS_CITATION, "relation-1") is Verdict.VIOLATION


def test_UNCERTAIN_관계에는_인용_존재_규칙이_미적용이다() -> None:
    checks = _checks(row([relation(judgment="UNCERTAIN", citations=())]))
    assert (
        verdict_of(checks, MeetingRule.PROPOSED_HAS_CITATION, "relation-1") is Verdict.NOT_APPLIED
    )


def test_입력과_같은_revision_이면_통과한다() -> None:
    checks = _checks(row([relation()]))
    assert verdict_of(checks, MeetingRule.REVISION_MATCHES, "relation-1") is Verdict.SATISFIED


def test_낡은_revision_을_가리키면_위반이다() -> None:
    checks = _checks(row([relation(revision=2)]))
    assert verdict_of(checks, MeetingRule.REVISION_MATCHES, "relation-1") is Verdict.VIOLATION


def test_요약_문장이_낡은_revision_을_가리키면_위반이다() -> None:
    given = row(summary_result=summary([], mentioned=(DECISION,)))
    sentence = given["regions"]["SUMMARY"]["result"]["paragraphs"][0]["sentences"][0]
    sentence["proposals"][0]["revision"] = 2
    checks = _checks(given)
    assert verdict_of(checks, MeetingRule.REVISION_MATCHES, "sentence-1-1") is Verdict.VIOLATION


def test_관계가_0건이면_관계_규칙은_미적용이다() -> None:
    checks = _checks(row([]))
    assert verdict_of(checks, MeetingRule.REGION_OUTPUT, "RELATIONS") is Verdict.NOT_APPLIED


def test_영역이_실패하면_그_영역_규칙은_미적용이다() -> None:
    checks = _checks(failed("RELATIONS"))
    assert verdict_of(checks, MeetingRule.REGION_OUTPUT, "RELATIONS") is Verdict.NOT_APPLIED
