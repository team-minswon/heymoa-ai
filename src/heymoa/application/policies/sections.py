"""무엇을 분석할지 정하는 데이터입니다."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = ["AnalysisPolicy", "SectionPolicy"]


class SectionPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    depends_on: tuple[str, ...] = ()


class AnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    sections: tuple[SectionPolicy, ...] = Field(min_length=1)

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
