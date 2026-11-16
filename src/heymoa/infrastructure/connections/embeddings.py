"""임베딩 제공자입니다. 기동 때 한 번 불러 살아 있는지만 봅니다."""

from contextlib import AsyncExitStack
from functools import lru_cache

import httpx
from langchain_openai import OpenAIEmbeddings

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.startup import verify_embeddings
from heymoa.infrastructure.observability.embeddings import MeasuredEmbeddings
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["EmbeddingConnection", "build_embeddings_source"]


class EmbeddingConnection(Connection):
    embeddings: Embeddings

    def __init__(self, settings: LlmSettings, policies: Policies) -> None:
        self._settings = settings
        self._policies = policies

    async def open(self, stack: AsyncExitStack) -> None:
        """동기 풀은 쓰지 않지만 넘기지 않으면 클라이언트가 자기 풀을 만들고 아무도 닫지 않습니다."""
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
    """임베딩 호출 한 벌입니다. 요청은 받은 풀로 나가고, 풀을 닫는 것은 만든 쪽입니다."""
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
    """인코더 생성이 비쌉니다. 임베딩 원본을 만들 때마다 새로 만들지 않습니다."""
    return TiktokenMeasure(model)


def _measured(spec: EmbeddingSpec, inner: OpenAIEmbeddings) -> Embeddings:
    """임베딩 호출을 재는 껍질입니다. 여기 하나로 네 호출 자리를 다 덮습니다."""
    return MeasuredEmbeddings(inner, model=spec.model, size_of=_measure(spec.model).size_of)
