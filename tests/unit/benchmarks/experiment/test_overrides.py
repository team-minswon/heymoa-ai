"""조건의 덮어쓰기가 틀리면 멈추고, 맞으면 가리킨 자리만 바꾸는지입니다."""

import pytest

from benchmarks.experiment.overrides import OverrideError, apply_overrides
from heymoa.infrastructure.policies.loading import Policies, load_policies

_PROMPT = "analysis/overview"


@pytest.fixture(scope="module")
def policies() -> Policies:
    return load_policies()


def test_정책에_없는_필드로_시작하면_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="analyss"):
        apply_overrides(policies, {"analyss.limits.retry": 0})


def test_목록에_없는_항목을_가리키면_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="목록"):
        apply_overrides(policies, {"analysis.sections.없는섹션.effort": "none"})


def test_가리킨_목록_항목을_바꾼다(policies: Policies) -> None:
    applied = apply_overrides(policies, {"analysis.sections.decisions.effort": "none"})
    decisions = next(s for s in applied.analysis.sections if s.key == "decisions")
    assert decisions.effort == "none"


def test_프롬프트에_문자열이_아닌_값은_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="문자열"):
        apply_overrides(policies, {f"prompt_fallbacks.{_PROMPT}": 3})


def test_없는_프롬프트_키는_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="overvieww"):
        apply_overrides(policies, {f"prompt_fallbacks.{_PROMPT}w": "다른 프롬프트"})


def test_덮어써도_받은_정책의_프롬프트는_그대로다(policies: Policies) -> None:
    before = policies.prompt_fallbacks[_PROMPT]
    apply_overrides(policies, {f"prompt_fallbacks.{_PROMPT}": "다른 프롬프트"})
    assert policies.prompt_fallbacks[_PROMPT] == before


def test_객체를_통째로_덮어쓰면_거부한다(policies: Policies) -> None:
    limits = policies.analysis.limits.model_dump() | {"retryy": 9}
    with pytest.raises(OverrideError, match="통째로"):
        apply_overrides(policies, {"analysis.limits": limits})
