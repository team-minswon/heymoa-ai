"""규칙 층 판정 한 줄의 공통 모양입니다. 네 자리(채팅·실시간·회의·프로젝트)가 같은 어휘를 씁니다."""

from benchmarks.grading.rule_checks import RuleCheck, Verdict


def test_위반_사유가_없으면_통과다() -> None:
    assert RuleCheck.from_violation("rule", "unit", None).verdict is Verdict.SATISFIED


def test_위반_사유가_있으면_그_사유의_위반이다() -> None:
    check = RuleCheck.from_violation("rule", "unit", "어겼습니다")
    assert (check.verdict, check.reason) == (Verdict.VIOLATION, "어겼습니다")


def test_판정자_몫은_기본으로_표시하지_않는다() -> None:
    assert RuleCheck("rule", "unit", Verdict.NOT_APPLIED, "사유").needs_judge is False
