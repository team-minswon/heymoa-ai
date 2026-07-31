from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

__all__ = ["build_embeddings"]

DUMMY_KEY = "EMPTY"
"""키를 안 보는 게이트웨이 구성에서도 클라이언트는 빈 키로 생성을 거절합니다."""

EMBEDDING_TIMEOUT_SECONDS = 20
"""안 걸면 기본 재시도까지 얹은 채 기다립니다. 긴 회의는 배치가 여러 번 나가서
바깥 상한에 먼저 닿고, 그러면 어디서 막혔는지 안 남습니다."""


def build_embeddings(model: str, api_key: str, base_url: str | None = None) -> OpenAIEmbeddings:
    """`base_url`은 임베딩 엔드포인트가 정말 있을 때만 넘기세요. 채팅 게이트웨이
    주소로 붙으면 404가 나고 그것이 색인 실패로 조용히 삼켜집니다.

    생성자에 직접 넘기지 않는 이유는 이 클래스의 인자 이름이 검사 도구마다 다르게
    보여서, 어느 쪽으로 적어도 한쪽이 막기 때문입니다. 이름이 틀리면 기동 때 바로
    터집니다.
    """
    return OpenAIEmbeddings.model_validate(
        {
            "model": model,
            "api_key": SecretStr(api_key or DUMMY_KEY),
            "base_url": base_url or None,
            "timeout": EMBEDDING_TIMEOUT_SECONDS,
        }
    )
