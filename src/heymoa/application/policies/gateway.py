"""게이트웨이 호출 방식을 정합니다."""

from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.nodes import ModelSpec

__all__ = ["EmbeddingSpec", "GatewayPolicy"]


class EmbeddingSpec(ModelSpec):
    """전사 임베딩 자리입니다. 추론도 프롬프트도 쓰지 않습니다."""

    timeout_seconds: float = Field(gt=0)
    """임베딩 호출 하나의 시간 상한(초)입니다."""


class GatewayPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    request_timeout_seconds: float = Field(gt=0)
    """채팅 호출 한 번의 시간 상한(초)입니다."""

    allowed_providers: tuple[str, ...]
    """회의 전사가 거쳐도 되는 provider 입니다. 비우면 기동이 막힙니다."""

    embedding: EmbeddingSpec
