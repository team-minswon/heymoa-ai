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
    RECEIPT,
    SAID_DECISION,
    cluster,
    evaluation,
    failed,
    relation,
    row,
    summary,
    verdict_of,
)

PAIR = f"pair-{ACTION}-{DECISION}"
FORBID = f"forbid-{DECISION}-{RECEIPT}"
_EDGE = load_cases(DATASETS / "samples" / "synthetic-meeting-edge-cases-27")
_POOL = load_cases(DATASETS / "samples" / "synthetic-meeting-proposal-cases-22")[
    "02-pool-background"
]


def test_필수_쌍이_기대대로_있으면_통과한다() -> None:
    checks = CASE.check(row([relation()]))
    assert verdict_of(checks, MeetingRule.EXPECTED_PAIR, PAIR) is Verdict.SATISFIED


def test_필수_쌍이_없으면_위반이다() -> None:
    checks = CASE.check(row([]))
    assert verdict_of(checks, MeetingRule.EXPECTED_PAIR, PAIR) is Verdict.VIOLATION


def test_필수_쌍의_방향이_뒤집히면_위반이다() -> None:
    checks = CASE.check(row([relation(ACTION, DECISION)]))
    assert verdict_of(checks, MeetingRule.EXPECTED_PAIR, PAIR) is Verdict.VIOLATION


def test_필수_쌍의_종류가_기대_밖이면_위반이다() -> None:
    checks = CASE.check(row([relation(kind="BACKGROUND")]))
    assert verdict_of(checks, MeetingRule.EXPECTED_PAIR, PAIR) is Verdict.VIOLATION


def test_필수_쌍이_기대한_발화를_인용하지_않으면_위반이다() -> None:
    checks = CASE.check(row([relation(citations=(SAID_DECISION,))]))
    assert verdict_of(checks, MeetingRule.EXPECTED_PAIR, PAIR) is Verdict.VIOLATION


def test_금지_쌍을_이으면_위반이다() -> None:
    checks = CASE.check(row([relation(DECISION, RECEIPT)]))
    assert verdict_of(checks, MeetingRule.FORBIDDEN_PAIR, FORBID) is Verdict.VIOLATION


def test_금지_쌍을_잇지_않으면_통과한다() -> None:
    checks = CASE.check(row([relation()]))
    assert verdict_of(checks, MeetingRule.FORBIDDEN_PAIR, FORBID) is Verdict.SATISFIED


def test_관계_영역이_실패하면_관계_기대는_미적용이다() -> None:
    checks = CASE.check(failed("RELATIONS"))
    assert verdict_of(checks, MeetingRule.EXPECTED_PAIR, PAIR) is Verdict.NOT_APPLIED


def _pool_axis_unit() -> str:
    assert _POOL.expectation is not None
    return f"evaluation-1-{_POOL.expectation.evaluation[0].axis.value}"


def _pool_proposal() -> str:
    assert _POOL.expectation is not None
    return _POOL.expectation.evaluation[0].proposals[0]


def test_기대한_축에서_기대한_명제를_근거로_관찰하면_통과한다() -> None:
    given = row(evaluation_result=evaluation(proposals=(_pool_proposal(),), citations=()))
    checks = _POOL.check(given)
    assert verdict_of(checks, MeetingRule.EVALUATION_AXIS, _pool_axis_unit()) is Verdict.SATISFIED


def test_기대한_축의_관찰이_없으면_위반이다() -> None:
    given = row(
        evaluation_result=evaluation(axis="DECISION_CLARITY", proposals=(_pool_proposal(),))
    )
    checks = _POOL.check(given)
    assert verdict_of(checks, MeetingRule.EVALUATION_AXIS, _pool_axis_unit()) is Verdict.VIOLATION


def test_평가의_의미_명제는_미적용이다() -> None:
    given = row(evaluation_result=evaluation(proposals=(_pool_proposal(),), citations=()))
    checks = _POOL.check(given)
    assert verdict_of(checks, MeetingRule.EVALUATION_MEANING, _pool_axis_unit()) is (
        Verdict.NOT_APPLIED
    )


def test_같은_묶음이어야_할_명제가_한_묶음이면_통과한다() -> None:
    checks = CASE.check(row(summary_result=summary([cluster(1, DECISION, ACTION)])))
    assert verdict_of(checks, MeetingRule.SAME_CLUSTER, "same-1") is Verdict.SATISFIED


def test_같은_묶음이어야_할_명제가_갈리면_위반이다() -> None:
    clusters = [cluster(1, DECISION), cluster(2, ACTION)]
    checks = CASE.check(row(summary_result=summary(clusters)))
    assert verdict_of(checks, MeetingRule.SAME_CLUSTER, "same-1") is Verdict.VIOLATION


def test_요약이_꼭_담을_명제를_참조하면_통과한다() -> None:
    given = row(summary_result=summary([cluster(1, DECISION, ACTION)], mentioned=(DECISION,)))
    checks = CASE.check(given)
    assert (
        verdict_of(checks, MeetingRule.SUMMARY_INCLUDES, f"include-{DECISION}") is Verdict.SATISFIED
    )


def test_요약이_꼭_담을_명제를_빠뜨리면_위반이다() -> None:
    given = row(summary_result=summary([cluster(1, DECISION, ACTION)], mentioned=(DECISION,)))
    checks = CASE.check(given)
    assert verdict_of(checks, MeetingRule.SUMMARY_INCLUDES, f"include-{ACTION}") is (
        Verdict.VIOLATION
    )


def test_규칙_층이_아직_안_보는_요약_기대는_미적용이다() -> None:
    case = _EDGE["19-large-hospital-rollout"]
    checks = case.check(row(summary_result=summary([cluster(1, DECISION)])))
    assert verdict_of(checks, MeetingRule.SUMMARY_UNCHECKED, "min_clusters") is Verdict.NOT_APPLIED


def test_기대값이_없는_케이스는_대조가_미적용이다() -> None:
    checks = replace(CASE, expectation=None).check(row([relation()]))
    assert verdict_of(checks, MeetingRule.EXPECTATION, "expect") is Verdict.NOT_APPLIED


def test_평가의_의미_명제는_판정자_몫으로_표시한다() -> None:
    given = row(evaluation_result=evaluation(proposals=(_pool_proposal(),), citations=()))
    (meaning,) = [
        check for check in _POOL.check(given) if check.rule is MeetingRule.EVALUATION_MEANING
    ]
    assert meaning.needs_judge
