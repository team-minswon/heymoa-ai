"""규칙 층의 판정 한 줄입니다. 채팅·실시간·회의·프로젝트 자리가 이 어휘 하나를 씁니다.

모델을 부르지 않고 기록 한 줄을 입력이나 케이스 기대에 비춥니다. **비춘 대상이 없으면 통과가 아니라
미적용입니다.** 빈 결과를 통과로 세면 아무것도 안 낸 자리가 규칙을 전부 지킨 것처럼 보입니다.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

__all__ = ["Findings", "RuleCheck", "Verdict", "check_rules", "skip_rules"]

_ROW = "row"
"""줄 전체를 한 번에 비춘 규칙의 단위 이름입니다."""


class Verdict(StrEnum):
    SATISFIED = "satisfied"
    VIOLATION = "violation"
    NOT_APPLIED = "not_applied"
    """코드가 비추지 못했습니다. 통과로 세지 않습니다."""


@dataclass(frozen=True, slots=True)
class RuleCheck:
    rule: str
    """규칙 이름입니다. 자리가 이름을 열거형으로 두면 그 멤버가 그대로 실립니다."""

    unit: str
    """무엇을 비췄나입니다. 산출 하나·기대 하나·줄 전체(`row`) 중 자리가 정합니다."""

    verdict: Verdict
    reason: str = ""
    """위반이면 무엇이 어겼는지, 미적용이면 왜 비추지 못했는지입니다. 통과면 비어 있습니다."""

    needs_judge: bool = False
    """판정자가 뒤집거나 대신 정할 판정입니다. 의미 조건 근사로만 난 위반과 자연어 기대입니다.

    실시간 끝 상태 대조는 근사 원장(`benchmarks.live.ledger`)에서 읽은 상태라 통과여도 이것을 켭니다.
    """

    @classmethod
    def from_violation(cls, rule: str, unit: str, violation: str | None) -> Self:
        """위반 사유가 없으면 통과, 있으면 그 사유의 위반입니다."""
        if violation is None:
            return cls(rule, unit, Verdict.SATISFIED)
        return cls(rule, unit, Verdict.VIOLATION, violation)


@dataclass(frozen=True, slots=True)
class Findings:
    """규칙 하나를 줄 전체에 비춘 결과입니다."""

    violations: tuple[str, ...]
    checked: int
    """비춘 대상의 수입니다. 0 이면 미적용입니다."""

    absent: str
    """비춘 대상이 없을 때의 사유입니다."""

    needs_judge: bool = False

    def to_check(self, rule: str) -> RuleCheck:
        if not self.checked:
            return RuleCheck(rule, _ROW, Verdict.NOT_APPLIED, self.absent, self.needs_judge)
        if self.violations:
            reason = "; ".join(self.violations)
            return RuleCheck(rule, _ROW, Verdict.VIOLATION, reason, self.needs_judge)
        return RuleCheck(rule, _ROW, Verdict.SATISFIED, "", self.needs_judge)


def check_rules[T](
    rules: Mapping[str, Callable[[T], Findings]], subject: T
) -> tuple[RuleCheck, ...]:
    return tuple(rule(subject).to_check(name) for name, rule in rules.items())


def skip_rules(rules: Iterable[str], reason: str) -> tuple[RuleCheck, ...]:
    """비출 산출이 없는 줄입니다. 규칙마다 미적용으로 남겨 규칙별 분모가 줄마다 같게 합니다."""
    return tuple(RuleCheck(rule, _ROW, Verdict.NOT_APPLIED, reason) for rule in rules)
