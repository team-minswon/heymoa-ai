"""LLM 호출에서 provider가 갈리는 지점.

프롬프트를 문자열 하나로 넘기지 않고 둘로 나눠 받는다. 어디까지가 여러 호출에서
반복되는 부분인지 알아야 캐시를 걸 수 있어서다. OpenAI는 그 부분을 알아서 찾아내지만,
Bedrock은 경계에 표시를 직접 넣어줘야 한다.

vLLM은 어댑터를 따로 만들 필요가 없다. OpenAI 호환 엔드포인트라 주소만 바꾸면 된다.
"""

from dataclasses import dataclass

from langchain_openai import ChatOpenAI

from heymoa_ai.infrastructure.config import Settings

__all__ = ["CachedPrompt", "build_chat_model"]


@dataclass(frozen=True, slots=True)
class CachedPrompt:
    """prefix는 여러 호출이 함께 쓰는 부분(전사 본문), instruction은 항목마다 다른 지시다.

    **순서를 바꾸면 캐시가 한 번도 걸리지 않는다.** OpenAI는 앞에서부터 일치하는
    구간만 캐시하므로, 지시를 앞에 두면 호출마다 다른 지점에서 갈라진다.
    """

    prefix: str
    instruction: str

    def render(self) -> str:
        return f"{self.prefix}\n\n---\n\n{self.instruction}"


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """openai와 vllm은 같은 클라이언트를 쓴다. bedrock은 어댑터를 만들 때 갈라진다."""
    if settings.llm_provider == "bedrock":
        raise NotImplementedError(
            "Bedrock 어댑터가 아직 없다. 캐시 지점을 직접 넣어야 한다 — docs/roadmap.md 참고"
        )
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.openai_api_key or None,  # type: ignore[arg-type]
        timeout=120,
    )
