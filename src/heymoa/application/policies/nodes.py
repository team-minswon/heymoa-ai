"""한 번의 모델 호출을 어떻게 할지입니다. 분석 항목도 채팅의 하위 agent도 이것을 씁니다."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["Effort", "NodeSpec"]


class Effort(StrEnum):
    """추론에 얼마나 태울지입니다. 모델마다 받는 값이 달라서, 안 받는 값을 주면 호출이 터집니다."""

    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class NodeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    effort: Effort = Effort.MEDIUM
    prompt: str = Field(min_length=1)
