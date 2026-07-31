from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = ["AnalysisResult"]


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    sections: Mapping[str, str]
    """없는 키와 빈 값은 다릅니다. 빈 값은 적을 것이 없었다는 뜻이고,
    키가 없으면 그 항목이 이 결과에 아예 없는 것입니다."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "sections", MappingProxyType(dict(self.sections)))
