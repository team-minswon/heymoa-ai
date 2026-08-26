"""한 번의 모델 호출을 어떻게 할지입니다. 분석 항목도 채팅의 하위 agent도 이것을 씁니다."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["Effort", "NodeSpec"]


class Effort(StrEnum):
    """추론에 얼마나 태울지입니다. 모델마다 받는 값이 달라서, 안 받는 값을 주면 호출이 터집니다."""

    NONE = "none"
    """추론을 끕니다. `gpt-5.6-luna` 가 받는 가장 낮은 값입니다 — `minimal` 은 안 받습니다.

    실측에서 live detect 는 `low` 에서도 `reasoning_tokens` 가 0 이었습니다. 이 판단에는
    애초에 추론을 안 쓰고 있다는 뜻이라, `none` 이 행동을 바꾸지 않을 수 있습니다.
    바꾸는지 아닌지는 재봐야 압니다.
    """
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class NodeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    effort: Effort = Effort.MEDIUM
    prompt: str = Field(min_length=1)
