"""무엇을 분석할지 정하는 데이터입니다."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["AnalysisLimits", "AnalysisPolicy", "SectionPolicy"]


class AnalysisLimits(BaseModel):
    """한 섹션이 태울 예산입니다.

    **재시도는 섹션마다 독립입니다.** 섹션이 서로를 안 보니까 흔들린 섹션 하나만 다시
    부르면 됩니다. 전체를 다시 도는 것과 다릅니다 — 그건 이미 성공한 섹션의 돈까지
    다시 씁니다.

    기본을 1로 두는 이유는 한 번의 시도 사슬이 15~30초 예산 안에 들어야 해서입니다.
    LangGraph 기본 3회는 그 예산과 양립하지 않습니다. **어느 섹션이 흔들리는지는
    Langfuse가 알려주고, 그때 그 섹션만 `SectionPolicy`에서 올립니다.**
    """

    model_config = ConfigDict(frozen=True)

    retry: int = Field(ge=0)
    """재시도 횟수입니다. 첫 시도는 안 셉니다. `0`이면 한 번만 부릅니다."""

    timeout_seconds: float = Field(gt=0)
    """한 번의 시도가 쓸 시간입니다. 재시도까지 하면 그 섹션의 최악이 이것의 두 배입니다."""


class SectionPolicy(NodeSpec):
    key: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    depends_on: tuple[str, ...] = ()
    """**비우는 것이 기본입니다.** 걸면 그 항목이 끝날 때까지 기다려서 전체 시간이
    가장 느린 항목 하나가 아니라 사슬의 합이 됩니다."""

    retry: int | None = Field(default=None, ge=0)
    """이 섹션만 다르게 할 때 씁니다. 비우면 `limits.retry`입니다.

    **여기가 섹션별 조절점입니다.** Langfuse에서 이 섹션만 재시도가 늘어난 것이
    보이면, 전체를 올리지 않고 이 한 줄만 올립니다.
    """

    timeout_seconds: float | None = Field(default=None, gt=0)
    """같은 이유의 조절점입니다. 긴 지시를 받는 섹션이 더 오래 걸립니다."""


class AnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    limits: AnalysisLimits
    """섹션이 자기 값을 안 적었을 때의 기본입니다."""

    sections: tuple[SectionPolicy, ...] = Field(min_length=1)

    def limits_for(self, section: SectionPolicy) -> AnalysisLimits:
        """그 섹션이 실제로 쓸 예산입니다. 섹션 값이 기본을 덮습니다."""
        return AnalysisLimits(
            retry=self.limits.retry if section.retry is None else section.retry,
            timeout_seconds=(
                self.limits.timeout_seconds
                if section.timeout_seconds is None
                else section.timeout_seconds
            ),
        )

    @model_validator(mode="after")
    def _dependencies_resolve(self) -> Self:
        _reject_duplicate_keys(self.sections)
        _reject_unknown_dependencies(self.sections)
        _reject_cycles(self.sections)
        return self


def _reject_duplicate_keys(sections: tuple[SectionPolicy, ...]) -> None:
    keys = [section.key for section in sections]
    if len(keys) != len(set(keys)):
        raise ValueError(f"섹션 키가 중복됩니다: {sorted(k for k in keys if keys.count(k) > 1)}")


def _reject_unknown_dependencies(sections: tuple[SectionPolicy, ...]) -> None:
    known = {section.key for section in sections}
    for section in sections:
        if unknown := set(section.depends_on) - known:
            raise ValueError(f"`{section.key}`가 없는 섹션에 의존합니다: {sorted(unknown)}")


def _reject_cycles(sections: tuple[SectionPolicy, ...]) -> None:
    pending = {section.key: set(section.depends_on) for section in sections}
    resolved: set[str] = set()
    while ready := {key for key, deps in pending.items() if deps <= resolved} - resolved:
        resolved |= ready
    if stuck := set(pending) - resolved:
        raise ValueError(f"섹션 의존에 순환이 있습니다: {sorted(stuck)}")
