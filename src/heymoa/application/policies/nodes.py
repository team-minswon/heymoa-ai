"""모델 호출 한 번의 방식을 정합니다."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = ["Capability", "Effort", "ModelSpec", "NodeSpec"]


class Capability(StrEnum):
    """자리가 모델에게 요구하는 기능입니다. 값은 요청 본문에 싣는 파라미터 이름이고, 게이트웨이가 신고하는 이름과 같아야 합니다."""

    STRUCTURED_OUTPUTS = "structured_outputs"
    TOOLS = "tools"
    REASONING = "reasoning"


class Effort(StrEnum):
    """추론 강도입니다. 모델마다 받는 값이 다릅니다."""

    NONE = "none"
    """추론을 끕니다."""
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ModelSpec(BaseModel):
    """모델 하나를 가리키는 자리입니다."""

    model_config = ConfigDict(frozen=True)

    model: str = Field(
        min_length=1,
        description="게이트웨이 slug 입니다. 접두사가 provider 소유자입니다.",
    )

    providers: tuple[str, ...] = ()
    """이 자리가 거쳐도 되는 provider 입니다. 비우면 전역 허용 목록을 쓰고, 전역 목록을 좁힐 수만 있습니다."""

    @field_validator("model")
    @classmethod
    def _is_slug(cls, value: str) -> str:
        """`소유자/이름` 꼴의 게이트웨이 slug 인지 확인합니다.

        Raises:
            ValueError: 두 조각이 아닐 때입니다.
        """
        owner, _, name = value.partition("/")
        if not owner or not name:
            raise ValueError(f"게이트웨이 slug 가 아닙니다: {value}. `소유자/이름` 이어야 합니다")
        return value

    def required_capabilities(self) -> frozenset[Capability]:
        """이 자리가 모델에게 요구하는 기능입니다. 기동 검증이 게이트웨이 신고와 대조합니다."""
        return frozenset()


class NodeSpec(ModelSpec):
    """추론 강도와 프롬프트가 붙는 호출 자리입니다."""

    effort: Effort = Effort.MEDIUM
    prompt: str = Field(min_length=1)

    def required_capabilities(self) -> frozenset[Capability]:
        """추론 기능을 강도와 관계없이 요구합니다."""
        return super().required_capabilities() | {Capability.REASONING}
