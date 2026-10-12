from collections.abc import Sequence
from typing import Any

from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.llm.models import provider_routing
from heymoa.infrastructure.persistence.search.embeddings import Embeddings

__all__ = ["GatewayTextEmbedder", "build_embeddings"]


def build_embeddings(
    spec: EmbeddingSpec,
    api_key: str,
    base_url: str,
    providers: tuple[str, ...],
    **client: Any,
) -> OpenAIEmbeddings:
    """채팅과 같은 게이트웨이 주소로, 같은 허용 목록을 들고 나갑니다.

    **전사 원문이 이 요청으로도 나갑니다.** 목록을 안 실으면 게이트웨이가 목록 밖
    provider 로 보낼 수 있습니다 — 이 모델을 서빙하는 곳이 하나가 아닙니다.

    생성자에 직접 넘기지 않는 이유는 이 클래스의 인자 이름이 검사 도구마다 다르게
    보여서, 어느 쪽으로 적어도 한쪽이 막기 때문입니다. 이름이 틀리면 기동 때 바로
    터집니다.
    """
    if not providers:
        raise ValueError("허용 provider 목록이 비었습니다. 임베딩 클라이언트를 만들 수 없습니다")
    return OpenAIEmbeddings.model_validate(
        {
            "model": spec.model,
            "api_key": SecretStr(api_key),
            "base_url": base_url,
            "timeout": spec.timeout_seconds,
            # **`extra_body` 를 `model_kwargs` 안에 둡니다.** 밖에 두면 pydantic 이
            # 여기로 옮기며 경고를 내고, `provider` 를 바로 넣으면 SDK 의 `create()`
            # 인자가 되어 `TypeError` 로 죽습니다.
            "model_kwargs": {
                "extra_body": {
                    "provider": provider_routing(providers, spec.required_capabilities())
                }
            },
            **client,
        }
    )


class GatewayTextEmbedder:
    """`TextEmbedder` 를 색인과 같은 게이트웨이 임베딩으로 구현합니다. 회의 간 안건 후보 고르기가 씁니다."""

    def __init__(self, embeddings: Embeddings) -> None:
        self._embeddings = embeddings

    async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        if not texts:
            return ()
        vectors = await self._embeddings.aembed_documents(list(texts))
        return tuple(tuple(v) for v in vectors)
