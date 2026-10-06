"""데이터셋 `expect/` 와 산출을 대조합니다. 뜻은 파일의 `expectKeys` 가 정합니다."""

from dataclasses import replace

from benchmarks.grading.rule_checks import Verdict
from benchmarks.meeting.cases import load_cases
from benchmarks.meeting.checks import MeetingRule
from tests.paths import DATASETS
from tests.unit.benchmarks.meeting.checks.rows import (
    ACTION,
    CASE,
    DECISION,
    row,
    section,
    summary,
    verdict_of,
)

_EDGE = load_cases(DATASETS / "samples" / "synthetic-meeting-edge-cases-27")
_POOL = load_cases(DATASETS / "samples" / "synthetic-meeting-proposal-cases-22")[
    "02-pool-background"
]


def test_평가와_관계_기대가_실린_옛_expect_장도_읽는다() -> None:
    assert _POOL.expectation is not None


def test_같은_묶음이어야_할_명제가_한_묶음이면_통과한다() -> None:
    checks = CASE.check(row(summary_result=summary([section(1, DECISION, ACTION)])))
    assert verdict_of(checks, MeetingRule.SAME_CLUSTER, "same-1") is Verdict.SATISFIED


def test_같은_묶음이어야_할_명제가_갈리면_위반이다() -> None:
    sections = [section(1, DECISION), section(2, ACTION)]
    checks = CASE.check(row(summary_result=summary(sections)))
    assert verdict_of(checks, MeetingRule.SAME_CLUSTER, "same-1") is Verdict.VIOLATION


def test_요약이_꼭_담을_명제를_참조하면_통과한다() -> None:
    given = row(summary_result=summary([section(1, DECISION, ACTION)], mentioned=(DECISION,)))
    checks = CASE.check(given)
    assert (
        verdict_of(checks, MeetingRule.SUMMARY_INCLUDES, f"include-{DECISION}") is Verdict.SATISFIED
    )


def test_요약이_꼭_담을_명제를_빠뜨리면_위반이다() -> None:
    given = row(summary_result=summary([section(1, DECISION, ACTION)], mentioned=(DECISION,)))
    checks = CASE.check(given)
    assert verdict_of(checks, MeetingRule.SUMMARY_INCLUDES, f"include-{ACTION}") is (
        Verdict.VIOLATION
    )


def test_규칙_층이_아직_안_보는_요약_기대는_미적용이다() -> None:
    case = _EDGE["19-large-hospital-rollout"]
    checks = case.check(row(summary_result=summary([section(1, DECISION)])))
    assert verdict_of(checks, MeetingRule.SUMMARY_UNCHECKED, "min_clusters") is Verdict.NOT_APPLIED


def test_기대값이_없는_케이스는_대조가_미적용이다() -> None:
    checks = replace(CASE, expectation=None).check(row())
    assert verdict_of(checks, MeetingRule.EXPECTATION, "expect") is Verdict.NOT_APPLIED


def test_관계_기대는_대조하지_않는다() -> None:
    checks = CASE.check(row(summary_result=summary([section(1, DECISION, ACTION)])))
    assert {check.rule for check in checks} <= {
        MeetingRule.SAME_CLUSTER,
        MeetingRule.DIFFERENT_CLUSTER,
        MeetingRule.SUMMARY_INCLUDES,
        MeetingRule.SUMMARY_EXCLUDES,
        MeetingRule.SUMMARY_UNCHECKED,
    }
