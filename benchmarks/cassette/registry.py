"""카세트를 문 클라이언트로 모델을 만듭니다.

`ModelRegistry` 를 상속해 **만드는 자리만** 덮습니다. 같은 요청이면 같은 인스턴스를 주는
규칙은 부모가 갖고 있고, 그것을 복제하면 두 벌이 되어 한쪽만 낡습니다.
"""

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_openai import OpenAIEmbeddings

from heymoa.application.policies.chat import WebSearchSpec
from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.gateway import client_factory
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.web_search import GatewayWebSearch

__all__ = ["CassetteRegistry"]


class CassetteRegistry(ModelRegistry):
    """모델 클라이언트가 카세트 transport 로 나가게 합니다."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        timeout_seconds: float,
        providers: tuple[str, ...],
        client: httpx.AsyncClient,
    ) -> None:
        super().__init__(api_key, base_url, timeout_seconds=timeout_seconds, providers=providers)
        self._client = client

    def chat_model(
        self,
        spec: NodeSpec,
        *,
        max_retries: int | None = None,
        output_token_limit: int | None = None,
        watch_progress: bool = False,
    ) -> BaseChatModel:
        options = client_factory.ClientOptions.of(
            spec,
            spec.providers or self._providers,
            max_retries=max_retries,
            output_token_limit=output_token_limit,
            watch_progress=watch_progress,
        )
        key = options.cache_key
        if key not in self._models:
            self._models[key] = client_factory.build(
                options,
                self._api_key,
                self._base_url,
                timeout_seconds=self._timeout_seconds,
                http_async_client=self._client,
            )
        return self._models[key]

    def embeddings(self, spec: EmbeddingSpec) -> OpenAIEmbeddings:
        """임베딩 클라이언트도 카세트 transport 로 나가게 합니다. 운영과 같은 함수로 만듭니다."""
        return build_embeddings(
            spec,
            self._api_key,
            self._base_url,
            spec.providers or self._providers,
            http_async_client=self._client,
        )

    def web_search(self, spec: WebSearchSpec, prompts: PromptSource) -> GatewayWebSearch:
        """웹 검색도 카세트 transport 로 나가게 합니다. 값은 응답의 `usage.cost` 로 계측이 셉니다.

        `client` 가 게이트웨이 주소와 인증을 가져야 합니다(`experiment/runner.py`).
        """
        return GatewayWebSearch(
            self._client,
            spec,
            prompts=prompts,
            providers=self._providers,
        )
