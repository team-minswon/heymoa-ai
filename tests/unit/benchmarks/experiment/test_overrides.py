"""조건의 덮어쓰기가 틀리면 멈추고, 맞으면 가리킨 자리만 바꾸는지입니다."""

from dataclasses import dataclass
from typing import cast

import pytest
from pydantic import BaseModel

from benchmarks.experiment.overrides import OverrideError, apply_overrides
from heymoa.application.policies.chat import ContextKind
from heymoa.infrastructure.policies.loading import Policies, load_policies

_PROMPT = "live/context"


class _Section(BaseModel):
    key: str
    effort: str


class _Report(BaseModel):
    sections: tuple[_Section, ...]


@dataclass(frozen=True, slots=True)
class _ListedPolicies:
    """항목을 `key` 로 가리는 모델 목록을 가진 정책입니다. 배포 정책에 지금 그런 목록이 없어 대역으로 봅니다."""

    report: _Report


_LISTED = cast(
    Policies,
    _ListedPolicies(
        _Report(
            sections=(
                _Section(key="overview", effort="medium"),
                _Section(key="decisions", effort="medium"),
            )
        )
    ),
)


@pytest.fixture(scope="module")
def policies() -> Policies:
    return load_policies()


def test_정책에_없는_필드로_시작하면_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="livee"):
        apply_overrides(policies, {"livee.context.effort": "low"})


def test_목록에_없는_항목을_가리키면_거부한다() -> None:
    with pytest.raises(OverrideError, match="목록"):
        apply_overrides(_LISTED, {"report.sections.없는섹션.effort": "none"})


def test_가리킨_목록_항목을_바꾼다() -> None:
    applied = cast(
        _ListedPolicies, apply_overrides(_LISTED, {"report.sections.decisions.effort": "none"})
    )
    decisions = next(s for s in applied.report.sections if s.key == "decisions")
    assert decisions.effort == "none"


def test_프롬프트에_문자열이_아닌_값은_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="문자열"):
        apply_overrides(policies, {f"prompt_fallbacks.{_PROMPT}": 3})


def test_없는_프롬프트_키는_거부한다(policies: Policies) -> None:
    with pytest.raises(OverrideError, match="contextw"):
        apply_overrides(policies, {f"prompt_fallbacks.{_PROMPT}w": "다른 프롬프트"})


def test_덮어써도_받은_정책의_프롬프트는_그대로다(policies: Policies) -> None:
    before = policies.prompt_fallbacks[_PROMPT]
    apply_overrides(policies, {f"prompt_fallbacks.{_PROMPT}": "다른 프롬프트"})
    assert policies.prompt_fallbacks[_PROMPT] == before


def test_객체를_통째로_덮어쓰면_거부한다(policies: Policies) -> None:
    context = policies.live.context.model_dump() | {"effortt": "low"}
    with pytest.raises(OverrideError, match="통째로"):
        apply_overrides(policies, {"live.context": context})


def test_채팅_근거_방식을_색인으로_바꾼다(policies: Policies) -> None:
    """실험이 `chat.profiles.chat.context: index` 로 `scoped` 와 맞댑니다."""
    updated = apply_overrides(policies, {"chat.profiles.chat.context": "index"})

    assert updated.chat.profiles["chat"].context is ContextKind.INDEX


def test_채팅_고쳐_쓰기는_배포에서_꺼져_있다(policies: Policies) -> None:
    assert policies.chat.profiles["chat"].repair.enabled is False


def test_실험이_채팅_고쳐_쓰기를_켠다(policies: Policies) -> None:
    updated = apply_overrides(policies, {"chat.profiles.chat.repair.enabled": True})

    assert updated.chat.profiles["chat"].repair.enabled is True


def test_실험이_표식_없는_줄의_문턱을_준다(policies: Policies) -> None:
    updated = apply_overrides(policies, {"chat.profiles.chat.repair.max_uncited_ratio": 0.5})

    assert updated.chat.profiles["chat"].repair.max_uncited_ratio == 0.5
