from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from heymoa.application.policies.gateway import EmbeddingSpec

__all__ = ["build_embeddings"]


def build_embeddings(spec: EmbeddingSpec, api_key: str, base_url: str) -> OpenAIEmbeddings:
    """채팅과 같은 게이트웨이 주소로 나갑니다. 한 주소가 세 표면을 다 갖습니다.

    생성자에 직접 넘기지 않는 이유는 이 클래스의 인자 이름이 검사 도구마다 다르게
    보여서, 어느 쪽으로 적어도 한쪽이 막기 때문입니다. 이름이 틀리면 기동 때 바로
    터집니다.
    """
    return OpenAIEmbeddings.model_validate(
        {
            "model": spec.model,
            "api_key": SecretStr(api_key),
            "base_url": base_url,
            "timeout": spec.timeout_seconds,
        }
    )
