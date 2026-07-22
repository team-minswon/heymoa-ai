from dataclasses import dataclass

from langchain_openai import ChatOpenAI

from heymoa_ai.infrastructure.config import Settings

__all__ = ["CachedPrompt", "build_chat_model"]


@dataclass(frozen=True, slots=True)
class CachedPrompt:
    """**prefix가 먼저 와야 캐시가 걸립니다.** OpenAI는 앞에서부터 일치하는 구간만 캐시해서
    지시를 앞에 두면 호출마다 다른 지점에서 갈라집니다.
    """

    prefix: str
    instruction: str

    def render(self) -> str:
        return f"{self.prefix}\n\n---\n\n{self.instruction}"


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """vLLM은 OpenAI 호환이라 base_url만 다릅니다. bedrock은 캐시 지점을 직접 넣어야 합니다."""
    if settings.llm_provider == "bedrock":
        raise NotImplementedError("Bedrock 어댑터가 아직 없다 — docs/roadmap.md 참고")
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.openai_api_key or None,  # type: ignore[arg-type]
        timeout=120,
    )
