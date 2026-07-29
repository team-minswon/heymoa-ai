from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

__all__ = ["build_embeddings"]

DUMMY_KEY = "EMPTY"
"""키를 안 보는 게이트웨이 구성에서도 클라이언트는 빈 키로 생성을 거절합니다."""

EMBEDDING_TIMEOUT_SECONDS = 20
"""안 걸면 기본 재시도까지 얹은 채 기다립니다. 긴 회의는 배치가 여러 번 나가서
바깥 상한에 먼저 닿고, 그러면 어디서 막혔는지 안 남습니다."""


def build_embeddings(
    model: str, api_key: str, base_url: str | None = None
) -> OpenAIEmbeddings:
    """`base_url`은 임베딩 엔드포인트가 정말 있을 때만 넘기세요. 채팅 게이트웨이
    주소로 붙으면 404가 나고 그것이 색인 실패로 조용히 삼켜집니다."""
    # mypy는 필드 이름을, Pylance는 별칭을 원합니다. 런타임은 둘 다 받아서 mypy를 따릅니다.
    return OpenAIEmbeddings(  # pyright: ignore[reportCallIssue]
        model=model,
        openai_api_key=SecretStr(api_key or DUMMY_KEY),
        openai_api_base=base_url or None,
        request_timeout=EMBEDDING_TIMEOUT_SECONDS,
    )
