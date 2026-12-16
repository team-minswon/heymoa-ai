"""프롬프트 버전과 활성화 이력입니다."""

from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "PINNED_PROMPT_VERSIONS",
    "PromptActivationDto",
    "PromptCatalogDto",
    "PromptOrigin",
    "PromptVersionDto",
]


class PromptOrigin(StrEnum):
    """버전 본문의 출처입니다."""

    YML = "yml"
    LAB = "lab"


@dataclass(frozen=True, slots=True)
class PromptVersionDto:
    name: str
    version: str
    text: str
    origin: PromptOrigin
    registered_at: datetime


@dataclass(frozen=True, slots=True)
class PromptActivationDto:
    """배포가 남긴 프롬프트 활성화 하나입니다."""

    name: str
    version: str
    deploy_commit: str
    activated_at: datetime


@dataclass(frozen=True, slots=True)
class PromptCatalogDto:
    """프롬프트 조회 한 번에 돌려주는 활성 버전, 전체 버전, 활성화 이력입니다."""

    active: Mapping[str, PromptVersionDto]
    versions: Sequence[PromptVersionDto]
    activations: Sequence[PromptActivationDto]


PINNED_PROMPT_VERSIONS: ContextVar[Mapping[str, str]] = ContextVar(
    "pinned_prompt_versions", default=MappingProxyType({})
)
"""실행 하나가 지정한 `{이름: 버전}` 입니다. 지정하지 않은 이름은 활성 버전을 씁니다."""
