from collections.abc import Mapping
from functools import lru_cache

import httpx
from langchain_openai import OpenAIEmbeddings
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy
from heymoa.infrastructure.config.settings import (
    ObservabilitySettings,
    ServerSettings,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import (
    LangfusePrompts,
    PromptSource,
    StaticPrompts,
)
from heymoa.infrastructure.observability.embeddings import MeasuredEmbeddings
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    FusedSearch,
    PgContextIndex,
    PgTranscriptIndex,
    PgTrigramSearch,
    PgVectorSearch,
)
from heymoa.infrastructure.policies.retrieval import TRANSCRIPT_SEARCH
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER

__all__ = [
    "build_context_index",
    "build_index",
    "build_live_embeddings",
    "build_prompts",
    "build_search",
    "build_server_client",
]


@lru_cache(maxsize=4)
def _measure(model: str) -> TiktokenMeasure:
    """인코더 생성이 비쌉니다. 임베딩 원본을 만들 때마다 새로 만들지 않습니다."""
    return TiktokenMeasure(model)


def _measured(settings: Settings, inner: OpenAIEmbeddings) -> Embeddings:
    """임베딩 호출을 재는 껍질을 씌웁니다. **여기 하나로 네 호출 자리를 다 덮습니다.**"""
    model = settings.llm.embedding_model
    return MeasuredEmbeddings(inner, model=model, size_of=_measure(model).size_of)


def build_live_embeddings(settings: Settings) -> Embeddings:
    """shortlist 의 의미 축에서 **질의 쪽**입니다.

    후보와 배치 임베딩은 피드 worker 가 같은 모델로 만들어 Postgres 에 남깁니다. 여기서
    사는 것은 cycle 이 기다리는 질의 하나뿐입니다.
    """
    return _measured(
        settings,
        build_embeddings(
            settings.llm.embedding_model,
            settings.llm.api_key.get_secret_value(),
            settings.llm.embedding_api_base,
        ),
    )


def build_index(settings: Settings, engine: AsyncEngine) -> PgTranscriptIndex:
    return PgTranscriptIndex(create_session_factory(engine), build_embeddings_source(settings))


def build_context_index(settings: Settings, engine: AsyncEngine) -> PgContextIndex:
    """선별이 읽는 쪽과 피드가 쓰는 쪽이 같은 표라 구현이 하나입니다."""
    return PgContextIndex(create_session_factory(engine), build_embeddings_source(settings))


def build_search(
    settings: Settings,
    engine: AsyncEngine,
    policy: TranscriptSearchPolicy = TRANSCRIPT_SEARCH,
) -> TranscriptSearch:
    """정책이 고른 레인만 조립합니다. 둘 이상이면 RRF로 합칩니다."""
    factory = create_session_factory(engine)
    lanes: list[TranscriptSearch] = []
    for channel in policy.lanes:
        if channel is RetrievalChannel.VECTOR:
            lanes.append(PgVectorSearch(factory, build_embeddings_source(settings)))
        else:
            lanes.append(PgTrigramSearch(factory, policy.trigram_threshold))
    if len(lanes) == 1:
        return lanes[0]
    return FusedSearch(lanes, policy.rrf_k)


def build_embeddings_source(settings: Settings) -> Embeddings:
    return _measured(
        settings,
        build_embeddings(
            settings.llm.embedding_model,
            settings.llm.api_key.get_secret_value(),
            settings.llm.embedding_api_base,
        ),
    )


def build_server_client(settings: ServerSettings) -> httpx.AsyncClient:
    """heymoa-server 전용입니다. **외부 provider와 클라이언트를 공유하지 않습니다** —
    인증이 다르고, 공유하면 내부 토큰이 남의 호스트로 나갈 길이 생깁니다."""
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=settings.timeout_seconds,
        headers={INTERNAL_TOKEN_HEADER: settings.internal_token.get_secret_value()},
    )


def build_prompts(settings: ObservabilitySettings, fallbacks: Mapping[str, str]) -> PromptSource:
    """Langfuse를 안 켰으면 yml의 값이 곧 프롬프트입니다.

    켰으면 yml이 fallback이 됩니다. 조회가 실패해도 기동이 안 막히는 이유입니다.
    """
    return LangfusePrompts(fallbacks) if settings.tracing_enabled else StaticPrompts(fallbacks)


def build_host_of(url: str) -> str:
    """로그에 자격증명을 싣지 않습니다. `@` 뒤만 남깁니다."""
    return url.rsplit("@", 1)[-1]
