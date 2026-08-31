"""한 번의 모델 호출을 어떻게 할지입니다. 분석 항목도 채팅의 하위 agent도 이것을 씁니다."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = ["Capability", "Effort", "ModelSpec", "NodeSpec"]


class Capability(StrEnum):
    """자리가 모델에게 요구하는 기능입니다.

    **값은 우리가 요청 본문에 싣는 파라미터 이름입니다.** 게이트웨이가 신고하는 이름과
    같아야 검증이 전송과 같은 것을 봅니다 — 다르면 검증이 통과한 호출이 거절당합니다.
    """

    STRUCTURED_OUTPUTS = "structured_outputs"
    TOOLS = "tools"
    REASONING = "reasoning"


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


class ModelSpec(BaseModel):
    """모델 하나를 가리키는 자리입니다. 추론도 프롬프트도 없는 임베딩이 여기서 멈춥니다."""

    model_config = ConfigDict(frozen=True)

    model: str = Field(
        min_length=1,
        description="게이트웨이 slug 입니다. 접두사가 provider 소유자입니다.",
    )

    providers: tuple[str, ...] = ()
    """이 자리가 나가도 되는 provider 입니다. **비면 전역 허용 목록을 씁니다.**

    자리마다 답이 다릅니다 — 데드라인이 짧은 자리는 빠른 곳으로 좁히고, 도구를 쓰는
    자리는 넓게 둡니다. 여기 적는 것은 전역 목록을 좁히는 것이고 넓히지 못합니다.
    """

    @field_validator("model")
    @classmethod
    def _is_slug(cls, value: str) -> str:
        """`소유자/이름` 두 조각입니다. 맨이름을 주면 게이트웨이가 404 를 냅니다.

        **여기서 안 막으면 기동까지 안 걸립니다.** 허용 provider 목록이 비어 있으면
        기동 검증이 그 앞에서 끝나서, 접두사가 빠진 자리가 검사를 통과합니다.
        """
        owner, _, name = value.partition("/")
        if not owner or not name:
            raise ValueError(f"게이트웨이 slug 가 아닙니다: {value}. `소유자/이름` 이어야 합니다")
        return value

    def required_capabilities(self) -> frozenset[Capability]:
        """이 자리가 모델에게 요구하는 기능입니다. 기동 검증이 게이트웨이 신고와 대조합니다.

        인스턴스 메서드입니다 — 요구가 설정값에 따라 달라지는 자리가 있습니다.
        """
        return frozenset()


class NodeSpec(ModelSpec):
    """추론 강도와 프롬프트가 붙는 호출 자리입니다."""

    effort: Effort = Effort.MEDIUM
    prompt: str = Field(min_length=1)

    def required_capabilities(self) -> frozenset[Capability]:
        """**강도와 무관하게 요구합니다.** `none` 은 인자를 빼는 것이 아니라 값이 `none` 인
        인자를 싣는 것이라, 그 기능 없는 provider 는 강도가 무엇이든 거절합니다."""
        return super().required_capabilities() | {Capability.REASONING}
