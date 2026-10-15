"""프롬프트 버전과 활성화 이력입니다. 정본은 `prompts.yml` 이고 DB 는 그 버전과 lab 후보를 쌓습니다."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

__all__ = ["PromptActivationDto", "PromptOrigin", "PromptVersionDto"]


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
