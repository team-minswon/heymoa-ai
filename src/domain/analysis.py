from collections.abc import Mapping
from dataclasses import dataclass

__all__ = ["AnalysisResult"]


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    sections: Mapping[str, str]

    def section(self, key: str) -> str:
        return self.sections.get(key, "")
