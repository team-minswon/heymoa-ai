"""임베딩 제공자 연결입니다. 기동 때 한 번 불러 살아 있는지 확인합니다."""

from contextlib import AsyncExitStack
from functools import lru_cache

import httpx
from langchain_openai import OpenAIEmbeddings

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.gateway.startup import verify_embeddings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.observability.model.embeddings import MeasuredEmbeddings
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["EmbeddingConnection", "build_embeddings_source"]


class EmbeddingConnection(Connection):
    embeddings: Embeddings

    def __init__(self, settings: LlmSettings, policies: Policies) -> None:
        self._settings = settings
        self._policies = policies

    async def open(self, stack: AsyncExitStack) -> None:
        http = await stack.enter_async_context(httpx.AsyncClient())
        sync_http = stack.enter_context(httpx.Client())
        self.embeddings = build_embeddings_source(
            self._settings, self._policies, http=http, sync_http=sync_http
        )

    async def check(self) -> None:
        await verify_embeddings(self.embeddings)


def build_embeddings_source(
    settings: LlmSettings,
    policies: Policies,
    *,
    http: httpx.AsyncClient,
    sync_http: httpx.Client,
) -> Embeddings:
    """임베딩 호출 원본을 만듭니다. 받은 풀로 요청을 보내고, 풀은 만든 쪽이 닫습니다."""
    spec = policies.gateway.embedding
    return _measured(
        spec,
        build_embeddings(
            spec,
            settings.api_key.get_secret_value(),
            settings.base_url,
            spec.providers or policies.gateway.allowed_providers,
            http_async_client=http,
            http_client=sync_http,
        ),
    )


@lru_cache(maxsize=4)
def _measure(model: str) -> TiktokenMeasure:
    """모델의 토큰 계측기를 캐시해 돌려줍니다."""
    return TiktokenMeasure(model)


def _measured(spec: EmbeddingSpec, inner: OpenAIEmbeddings) -> Embeddings:
    """임베딩 호출을 계측하는 껍질을 씌웁니다."""
    return MeasuredEmbeddings(inner, model=spec.model, size_of=_measure(spec.model).size_of)
