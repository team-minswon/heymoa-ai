"""프롬프트 버전과 활성화 이력입니다. 정본은 `policies/prompts/` 이고 DB 는 그 버전과 lab 후보를 쌓습니다."""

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
    """버전 본문이 어디서 왔는가입니다."""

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
    """활성화는 배포만 합니다. 그래서 줄마다 배포 커밋이 있습니다."""

    name: str
    version: str
    deploy_commit: str
    activated_at: datetime


@dataclass(frozen=True, slots=True)
class PromptCatalogDto:
    """조회 한 번에 돌려주는 전부입니다. 응답에 어느 본문을 실을지는 표면이 정합니다."""

    active: Mapping[str, PromptVersionDto]
    versions: Sequence[PromptVersionDto]
    activations: Sequence[PromptActivationDto]


PINNED_PROMPT_VERSIONS: ContextVar[Mapping[str, str]] = ContextVar(
    "pinned_prompt_versions", default=MappingProxyType({})
)
"""실행 하나가 지정한 `{이름: 버전}` 입니다. 지정하지 않은 이름은 활성 버전을 씁니다.

태스크마다 문맥이 복사되므로 지정한 실행만 그 버전으로 돕니다. 넣는 쪽은 배치 실행(APP-1084)입니다.
"""
