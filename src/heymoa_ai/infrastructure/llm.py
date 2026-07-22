"""LLM 호출의 provider 경계.

캐시 경계를 **데이터로** 표현한다 — 문자열 하나로 넘기면 어디까지가 재사용 구간인지
어댑터가 알 수 없다. OpenAI는 접두를 자동으로 캐시하고, Bedrock은 그 자리에
cachePoint를 꽂아야 한다.

vLLM은 어댑터가 0개다 — OpenAI 호환 엔드포인트라 base_url만 다르다.
"""

from dataclasses import dataclass

from langchain_openai import ChatOpenAI

from heymoa_ai.infrastructure.config import Settings

__all__ = ["CachedPrompt", "build_chat_model"]


@dataclass(frozen=True, slots=True)
class CachedPrompt:
    """prefix는 여러 호출이 공유하는 구간(전사), instruction은 항목별 지시다.

    **순서를 바꾸면 캐시가 한 번도 안 먹는다** — OpenAI는 가장 긴 공통 접두만 캐시한다.
    """

    prefix: str
    instruction: str

    def render(self) -> str:
        return f"{self.prefix}\n\n---\n\n{self.instruction}"


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """openai와 vllm이 같은 클라이언트를 쓴다. bedrock은 어댑터가 생길 때 갈라진다."""
    if settings.llm_provider == "bedrock":
        raise NotImplementedError(
            "Bedrock 어댑터는 아직 없다. cachePoint 삽입이 필요하다 — docs/roadmap.md 참고"
        )
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.openai_api_key or None,  # type: ignore[arg-type]
        timeout=120,
    )
