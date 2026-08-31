"""게이트웨이를 어떻게 부를지입니다. 주소와 키는 여기 없습니다 — 그쪽은 `config/`가 갖습니다."""

from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.nodes import ModelSpec

__all__ = ["EmbeddingSpec", "GatewayPolicy"]


class EmbeddingSpec(ModelSpec):
    """전사 임베딩 자리입니다. **`NodeSpec`을 상속하지 않습니다** — 추론도 프롬프트도 안 씁니다.

    요구 기능이 비어 있는 것은 게이트웨이 모델 목록에 임베딩이 하나도 없어서입니다.
    기동 검증이 이 자리에서는 능력을 못 보고 살아있음만 확인합니다.
    """

    timeout_seconds: float = Field(gt=0)
    """안 걸면 기본 재시도까지 얹은 채 기다립니다. 긴 회의는 배치가 여러 번 나가서
    바깥 상한에 먼저 닿고, 그러면 어디서 막혔는지 안 남습니다."""

    max_chunk_size: int = Field(gt=0)
    """색인 조각의 토큰 상한입니다. 임베딩 모델과 짝인 값이라 같은 자리에 있습니다."""


class GatewayPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    request_timeout_seconds: float = Field(gt=0)
    """한 번의 채팅 호출 상한입니다. 섹션과 턴의 예산은 부르는 쪽이 따로 겁니다."""

    allowed_providers: tuple[str, ...]
    """회의 전사가 지나도 되는 provider 입니다. 게이트웨이가 신고하는 이름을 씁니다.

    **비우면 기동이 막힙니다.** 빈 목록은 "제한 없음"이 아니라 통제 포기입니다.
    넓히면 가용성이 오르고 전사가 지나는 범위가 같이 넓어집니다 — 사람이 정합니다.
    """

    embedding: EmbeddingSpec
