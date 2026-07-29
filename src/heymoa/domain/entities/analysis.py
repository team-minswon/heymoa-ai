from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = ["AnalysisResult"]


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    sections: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "sections", MappingProxyType(dict(self.sections)))

    def section(self, key: str) -> str:
        return self.sections.get(key, "")
