from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = ["ToolCredentialsDto"]


@dataclass(frozen=True, slots=True)
class ToolCredentialsDto:
    """외부 도구의 단기 토큰입니다. 서비스가 받아서 인터페이스로 그대로 넘깁니다."""

    values: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))

    def __repr__(self) -> str:
        return f"ToolCredentials(tools={sorted(self.values)})"
