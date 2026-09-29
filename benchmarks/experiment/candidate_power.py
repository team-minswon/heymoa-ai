"""Paired binary 판정의 고정 표본 수와 검정력 계산입니다."""

import math
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = ["PowerBinding", "PowerPlan", "load_power_plan", "power_at", "power_problems"]


class PowerBinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    artifact: str = Field(min_length=1)
    minimum_holdout_cases: int = Field(ge=100)


class PowerPlan(BaseModel):
    """결과를 보지 않고 고정한 exact conditional McNemar 설계입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    method: str = Field(pattern="^exact_conditional_mcnemar$")
    calculation: str = Field(min_length=1)
    alternative: str = Field(pattern="^candidate_better_one_sided$")
    alpha: float = Field(gt=0, lt=1)
    target_power: float = Field(gt=0, lt=1)
    candidate_only_correct: float = Field(gt=0, lt=1)
    baseline_only_correct: float = Field(gt=0, lt=1)
    effect_difference: float = Field(gt=0, lt=1)
    disagreement_rate: float = Field(gt=0, lt=1)
    assumptions_are_hypotheses: bool
    computed_minimum_cases: int = Field(ge=100)
    achieved_power: float = Field(gt=0, lt=1)
    holdout_a_cases: int = Field(ge=100)
    holdout_b_cases: int = Field(ge=100)
    holdout_a_role: str = Field(min_length=1)
    holdout_b_role: str = Field(min_length=1)
    sources: tuple[str, ...] = Field(min_length=1)
    redesign_use: str = Field(min_length=1)

    @model_validator(mode="after")
    def require_declared_arithmetic(self) -> "PowerPlan":
        if not self.assumptions_are_hypotheses:
            raise ValueError("effect와 discordance 가정은 관측값이 아닌 hypothesis여야 합니다")
        if not math.isclose(
            self.effect_difference,
            self.candidate_only_correct - self.baseline_only_correct,
            abs_tol=1e-12,
        ):
            raise ValueError("effect_difference가 discordant proportion 차이와 다릅니다")
        if not math.isclose(
            self.disagreement_rate,
            self.candidate_only_correct + self.baseline_only_correct,
            abs_tol=1e-12,
        ):
            raise ValueError("disagreement_rate가 discordant proportion 합과 다릅니다")
        return self


def load_power_plan(path: Path) -> PowerPlan:
    """동결 power-analysis YAML을 읽습니다."""
    return PowerPlan.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def power_at(plan: PowerPlan, cases: int) -> float:
    """Exact conditional McNemar 검정의 unconditional power입니다."""
    disagreement = plan.disagreement_rate
    win_given_disagreement = plan.candidate_only_correct / disagreement
    return _power_at(cases, disagreement, win_given_disagreement, plan.alpha)


@cache
def _power_at(
    cases: int, disagreement: float, win_given_disagreement: float, alpha: float
) -> float:
    return sum(
        _binomial_pmf(discordant, cases, disagreement)
        * _conditional_power(discordant, win_given_disagreement, alpha)
        for discordant in range(cases + 1)
    )


def power_problems(plan: PowerPlan, binding: PowerBinding) -> tuple[str, ...]:
    """계산 결과와 A/B 표본 수가 사전등록과 같은지 확인합니다."""
    minimum = next(
        cases for cases in range(1, 100_001) if power_at(plan, cases) >= plan.target_power
    )
    problems = []
    if minimum != plan.computed_minimum_cases:
        problems.append(f"계산한 최소 표본은 {minimum}건입니다")
    actual = power_at(plan, plan.computed_minimum_cases)
    if not math.isclose(actual, plan.achieved_power, abs_tol=1e-12):
        problems.append(f"최소 표본의 검정력은 {actual:.15f}입니다")
    if plan.computed_minimum_cases < binding.minimum_holdout_cases:
        problems.append("검정력 산정 표본이 code gate 최소 100건보다 작습니다")
    if min(plan.holdout_a_cases, plan.holdout_b_cases) < plan.computed_minimum_cases:
        problems.append("holdout A/B가 검정력 산정 최소 표본보다 작습니다")
    return tuple(problems)


def _conditional_power(discordant: int, probability: float, alpha: float) -> float:
    threshold = next(
        (
            wins
            for wins in range(discordant + 1)
            if _binomial_survival(wins, discordant, 0.5) <= alpha
        ),
        discordant + 1,
    )
    return _binomial_survival(threshold, discordant, probability)


def _binomial_survival(at_least: int, trials: int, probability: float) -> float:
    return sum(
        _binomial_pmf(successes, trials, probability) for successes in range(at_least, trials + 1)
    )


def _binomial_pmf(successes: int, trials: int, probability: float) -> float:
    return (
        math.comb(trials, successes)
        * probability**successes
        * (1 - probability) ** (trials - successes)
    )
