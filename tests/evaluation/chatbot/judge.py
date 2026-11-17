"""평가용 임베딩에도 서비스와 같은 provider 허용 목록을 적용합니다."""

from typing import Any

from openai import AsyncOpenAI
from ragas.embeddings import OpenAIEmbeddings

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.llm.gateway.client_factory import provider_routing


class RoutedEmbeddings(OpenAIEmbeddings):
    def __init__(
        self, client: AsyncOpenAI, spec: EmbeddingSpec, providers: tuple[str, ...]
    ) -> None:
        if not providers:
            raise ValueError("허용 provider 목록이 비었습니다")
        super().__init__(client=client, model=spec.model)
        self._routing = {"provider": provider_routing(providers, spec.required_capabilities())}

    async def aembed_text(self, text: str, **kwargs: Any) -> list[float]:
        return await super().aembed_text(text, **{**kwargs, "extra_body": self._routing})

    async def aembed_texts(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        return await super().aembed_texts(texts, **{**kwargs, "extra_body": self._routing})
