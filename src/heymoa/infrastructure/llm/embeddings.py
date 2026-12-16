from collections.abc import Sequence
from typing import Any

from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.llm.gateway.client_factory import provider_routing
from heymoa.infrastructure.persistence.search.embeddings import Embeddings

__all__ = ["GatewayTextEmbedder", "build_embeddings"]


def build_embeddings(
    spec: EmbeddingSpec,
    api_key: str,
    base_url: str,
    providers: tuple[str, ...],
    **client: Any,
) -> OpenAIEmbeddings:
    """채팅과 같은 게이트웨이 주소와 허용 목록으로 임베딩 클라이언트를 만듭니다."""
    if not providers:
        raise ValueError("허용 provider 목록이 비었습니다. 임베딩 클라이언트를 만들 수 없습니다")
    return OpenAIEmbeddings.model_validate(
        {
            "model": spec.model,
            "api_key": SecretStr(api_key),
            "base_url": base_url,
            "timeout": spec.timeout_seconds,
            "model_kwargs": {
                "extra_body": {
                    "provider": provider_routing(providers, spec.required_capabilities())
                }
            },
            **client,
        }
    )


class GatewayTextEmbedder:
    """`TextEmbedder` 를 색인과 같은 게이트웨이 임베딩으로 구현합니다."""

    def __init__(self, embeddings: Embeddings) -> None:
        self._embeddings = embeddings

    async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        if not texts:
            return ()
        vectors = await self._embeddings.aembed_documents(list(texts))
        return tuple(tuple(v) for v in vectors)
