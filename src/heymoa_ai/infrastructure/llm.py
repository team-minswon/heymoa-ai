from dataclasses import dataclass
from typing import Any

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from heymoa_ai.infrastructure.config import Settings

__all__ = ["CachedPrompt", "build_chat_model", "build_embeddings"]

VLLM_DUMMY_KEY = "EMPTY"
"""vLLM은 키를 보지 않지만 OpenAI 클라이언트는 비어 있으면 생성 자체를 거절합니다.

여기서 안 채우면 lifespan에서 죽어서 서버가 아예 안 뜹니다.
"""


@dataclass(frozen=True, slots=True)
class CachedPrompt:
    """**prefix가 먼저 와야 캐시가 걸립니다.** OpenAI는 앞에서부터 일치하는 구간만 캐시해서
    지시를 앞에 두면 호출마다 다른 지점에서 갈라집니다.
    """

    prefix: str
    instruction: str

    def render(self) -> str:
        return f"{self.prefix}\n\n---\n\n{self.instruction}"


def build_chat_model(settings: Settings, *, for_chat: bool = False) -> ChatOpenAI:
    """vLLM은 OpenAI 호환이라 base_url만 다릅니다. bedrock은 캐시 지점을 직접 넣어야 합니다.

    `for_chat`이면 채팅용 추론 강도를 씁니다. **분석과 갈라놓는 이유는 기다리는 사람이
    다르기 때문입니다** — 분석은 배치라 아무도 안 보고 있고, 채팅은 사람이 빈 화면을
    보며 기다립니다 (APP-236).
    """
    if settings.llm_provider == "bedrock":
        raise NotImplementedError("Bedrock 어댑터가 아직 없다 — docs/roadmap.md 참고")
    fallback_key = VLLM_DUMMY_KEY if settings.llm_provider == "vllm" else None
    # **설정했을 때만 넘깁니다.** 빈 문자열을 보내면 요청이 거절되고, 우리가 임의의
    # 기본값을 정하면 모델을 바꿀 때 그 값이 조용히 따라다닙니다. 안 넘기면 provider가
    # 자기 기본값을 씁니다.
    tuning: dict[str, Any] = {}
    effort = settings.llm_reasoning_effort
    if for_chat:
        effort = settings.llm_chat_reasoning_effort or effort
    if effort:
        tuning["reasoning_effort"] = effort
    return ChatOpenAI(
        model=settings.llm_model,
        **tuning,
        # `.env.example`을 그대로 복사하면 빈 문자열로 들어옵니다. 그대로 넘기면
        # 기본 엔드포인트로 못 돌아가고 빈 주소로 붙으려 합니다.
        base_url=settings.llm_base_url or None,
        api_key=settings.openai_api_key.get_secret_value() or fallback_key,  # type: ignore[arg-type]
        # 지금은 스트리밍을 안 쓰지만 채팅 agent는 SSE로 흘려보냅니다. OpenAI는 스트리밍일 때
        # 토큰 사용량을 기본으로 안 주고, 그러면 관측 도구에서 토큰이 조용히 사라집니다.
        stream_usage=True,
        timeout=120,
    )


def build_embeddings(settings: Settings) -> OpenAIEmbeddings:
    """전사 임베딩 클라이언트입니다.

    `base_url`을 안 넘깁니다 — vLLM은 임베딩 엔드포인트를 안 주는 구성이 흔한데,
    그럴 때 채팅 주소로 붙으면 404가 나고 그게 임베딩 실패로 조용히 삼켜집니다.

    **vLLM 구성에서도 기동은 돼야 합니다.** lifespan이 이 클라이언트를 항상 만드는데,
    키가 비면 `OpenAIEmbeddings`가 생성 자체를 거절해서 — 임베딩이 아니라 **앱 기동이**
    죽습니다. `build_chat_model`과 같은 더미 키를 씁니다. 임베딩 실패는 노드가 삼킵니다.
    """
    fallback_key = VLLM_DUMMY_KEY if settings.llm_provider == "vllm" else None
    return OpenAIEmbeddings(
        model=settings.embedding_model,
        api_key=settings.openai_api_key.get_secret_value() or fallback_key,  # type: ignore[arg-type]
        # 안 걸면 기본 재시도까지 얹은 채 무한정 기다립니다. 긴 회의는 배치가 여러 번 나가서
        # 노드 쪽 상한(EMBED_TIMEOUT)에 먼저 닿고, 그러면 어디서 막혔는지가 안 남습니다.
        timeout=20,
    )
