"""한 번의 모델 호출을 어떻게 할지입니다. 분석 항목도 채팅의 하위 agent도 이것을 씁니다."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["Effort", "NodeSpec"]


class Effort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class NodeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    effort: Effort = Effort.MEDIUM
    prompt: str = Field(min_length=1)
