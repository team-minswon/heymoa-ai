"""산출 자체가 지켜야 하는 규칙입니다. 기대값 없이 입력만 보고 판정합니다."""

from typing import Any

from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.checks import MeetingRule, check_outputs
from tests.unit.benchmarks.meeting.checks.rows import (
    CASE,
    DECISION,
    failed,
    row,
    section,
    summary,
    verdict_of,
)


def _checks(given: dict[str, Any]) -> tuple[RuleCheck, ...]:
    return check_outputs(given, CASE.inputs)


def test_요약_문장이_낡은_revision_을_가리키면_위반이다() -> None:
    given = row(summary_result=summary([section(1, DECISION)], mentioned=(DECISION,)))
    sentence = given["regions"]["SUMMARY"]["result"]["sections"][0]["description"][0]
    sentence["proposals"][0]["revision"] = 2
    checks = _checks(given)
    assert verdict_of(checks, MeetingRule.REVISION_MATCHES, "sentence-1-1") is Verdict.VIOLATION


def test_요약_안건이_0건이면_요약_규칙은_미적용이다() -> None:
    checks = _checks(row(summary_result=summary([])))
    assert verdict_of(checks, MeetingRule.REGION_OUTPUT, "SUMMARY") is Verdict.NOT_APPLIED


def test_영역이_실패하면_그_영역_규칙은_미적용이다() -> None:
    checks = _checks(failed("SUMMARY"))
    assert verdict_of(checks, MeetingRule.REGION_OUTPUT, "SUMMARY") is Verdict.NOT_APPLIED
