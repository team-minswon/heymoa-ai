import os
from collections.abc import Mapping
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

import httpx
from langchain_openai import OpenAIEmbeddings

from heymoa.application.interfaces.prompts import PromptLookup
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy
from heymoa.application.policies.runtime import AnalysisQueuePolicy
from heymoa.infrastructure.config.settings import (
    ServerSettings,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.db_prompts import DbPrompts
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.observability.embeddings import MeasuredEmbeddings
from heymoa.infrastructure.observability.prompts import PromptSourceObserver
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    FusedTranscriptReader,
    ProposalIndexDao,
    ProposalSearchDao,
    TranscriptIndexDao,
    TranscriptTrigramDao,
    TranscriptVectorDao,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.policies.retrieval import TRANSCRIPT_SEARCH
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER

__all__ = [
    "build_proposal_index",
    "build_proposal_search",
    "build_embeddings_source",
    "build_gateway_client",
    "build_host_of",
    "build_index",
    "build_judge_client",
    "build_prompts",
    "build_search",
    "build_server_client",
    "build_async_sqs_client",
    "sqs_client_config",
    "build_sqs_client",
]


@lru_cache(maxsize=4)
def _measure(model: str) -> TiktokenMeasure:
    """인코더 생성이 비쌉니다. 임베딩 원본을 만들 때마다 새로 만들지 않습니다."""
    return TiktokenMeasure(model)


def _measured(spec: EmbeddingSpec, inner: OpenAIEmbeddings) -> Embeddings:
    """임베딩 호출을 재는 껍질을 씌웁니다. **여기 하나로 네 호출 자리를 다 덮습니다.**"""
    return MeasuredEmbeddings(inner, model=spec.model, size_of=_measure(spec.model).size_of)


def build_index(registry: Registry) -> TranscriptIndexDao:
    return registry.get(TranscriptIndexDao)


def build_proposal_index(policies: Policies, registry: Registry) -> ProposalIndexDao:
    """선별이 읽는 쪽과 피드가 쓰는 쪽이 같은 표라 구현이 하나입니다."""
    return registry.create(ProposalIndexDao, revival_batches=policies.indexing.revival_batches)


def build_proposal_search(
    registry: Registry,
    policy: TranscriptSearchPolicy = TRANSCRIPT_SEARCH,
) -> ProposalSearchDao:
    """채팅이 명제를 뜻으로 찾는 쪽입니다. 표면 축 문턱은 전사 검색과 같은 값을 씁니다."""
    return registry.create(ProposalSearchDao, threshold=policy.trigram_threshold)


def build_search(
    registry: Registry,
    policy: TranscriptSearchPolicy = TRANSCRIPT_SEARCH,
) -> TranscriptReader:
    """정책이 고른 레인만 조립합니다. 둘 이상이면 RRF로 합칩니다."""
    lanes: list[TranscriptReader] = []
    for channel in policy.lanes:
        if channel is RetrievalChannel.VECTOR:
            lanes.append(registry.get(TranscriptVectorDao))
        else:
            lanes.append(registry.create(TranscriptTrigramDao, threshold=policy.trigram_threshold))
    if len(lanes) == 1:
        return lanes[0]
    return FusedTranscriptReader(lanes, policy.rrf_k)


def build_embeddings_source(
    settings: Settings,
    policies: Policies,
    *,
    http: httpx.AsyncClient,
    sync_http: httpx.Client,
) -> Embeddings:
    """임베딩 호출 한 벌입니다. 요청은 받은 풀로 나가고, 풀을 닫는 것은 만든 쪽입니다.

    동기 풀은 쓰지 않지만 넘기지 않으면 클라이언트가 자기 풀을 만들고 아무도 닫지 않습니다.
    """
    spec = policies.gateway.embedding
    return _measured(
        spec,
        build_embeddings(
            spec,
            settings.llm.api_key.get_secret_value(),
            settings.llm.base_url,
            spec.providers or policies.gateway.allowed_providers,
            http_async_client=http,
            http_client=sync_http,
        ),
    )


def build_gateway_client(settings: Settings, policies: Policies) -> httpx.AsyncClient:
    """기동 검증이 게이트웨이 모델 목록을 읽는 데만 씁니다. 모델 호출은 이 클라이언트로 안 갑니다.

    주소가 없으면 여기서 끊습니다. 모델 이름이 게이트웨이 slug 라, 주소 없이 뜨면 첫
    호출에서 없는 모델로 404 를 받습니다.
    """
    if not settings.llm.base_url:
        raise ValueError("GATEWAY_BASE_URL이 비었습니다. 게이트웨이 주소가 있어야 기동합니다")
    return httpx.AsyncClient(
        base_url=settings.llm.base_url,
        timeout=policies.gateway.request_timeout_seconds,
        headers={"Authorization": f"Bearer {settings.llm.api_key.get_secret_value()}"},
    )


def build_server_client(settings: ServerSettings) -> httpx.AsyncClient:
    """heymoa-server 전용입니다. **외부 provider와 클라이언트를 공유하지 않습니다** —
    인증이 다르고, 공유하면 내부 토큰이 남의 호스트로 나갈 길이 생깁니다."""
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=settings.timeout_seconds,
        headers={INTERNAL_TOKEN_HEADER: settings.internal_token.get_secret_value()},
    )


def build_prompts(
    versions: PromptLookup, fallbacks: Mapping[str, str], *, prefix: str = ""
) -> PromptSource:
    """DB 의 활성 버전이 프롬프트입니다. 활성 버전이 없거나 DB 를 못 읽으면 yml 로 돕니다."""
    return DbPrompts(versions, fallbacks, PromptSourceObserver(), prefix=prefix)


def build_host_of(url: str) -> str:
    """로그에 자격증명을 싣지 않습니다. `@` 뒤만 남깁니다."""
    return url.rsplit("@", 1)[-1]


def build_sqs_client() -> Any:
    """SQS 라이브러리는 큐를 꺼 둔 배포에 싣지 않으려고 여기서 import 합니다."""
    import boto3

    return boto3.client("sqs", region_name=os.environ.get("AWS_REGION") or None)


def build_async_sqs_client(policy: AnalysisQueuePolicy) -> Any:
    """`async with` 로 여는 aioboto3 SQS 클라이언트입니다. 분석 큐 소비자가 씁니다."""
    import aioboto3

    return aioboto3.Session().client(
        "sqs", region_name=os.environ.get("AWS_REGION") or None, config=sqs_client_config(policy)
    )


def sqs_client_config(policy: AnalysisQueuePolicy) -> Any:
    """호출마다 연결·읽기 시한과 시도 횟수를 겁니다. 기본값은 시도당 60초 · 5회라 한 호출이 5분 매달립니다.

    `max_attempts` 는 botocore 에서 재시도 횟수(첫 시도 제외)라 첫 시도를 포함하는 `total_max_attempts` 로 넘깁니다.
    """
    from aiobotocore.config import AioConfig

    return AioConfig(
        connect_timeout=policy.connect_timeout_seconds,
        read_timeout=policy.read_timeout_seconds,
        retries={"total_max_attempts": policy.max_attempts, "mode": "standard"},
    )


def build_judge_client(settings: Settings, policies: Policies) -> httpx.AsyncClient | None:
    """명제 판정 요청 한 벌입니다. 회의 본문이 판정 제공자로 나가므로 스위치가 꺼져 있으면 만들지 않습니다.

    실시간 cycle 과 색인 작업이 나눠 쓰고, 닫는 것은 연결 단계입니다.
    """
    if not policies.lane.judge_enabled:
        return None
    origin = urlsplit(settings.llm.base_url)
    return httpx.AsyncClient(
        base_url=f"{origin.scheme}://{origin.netloc}",
        headers={"Authorization": f"Bearer {settings.llm.api_key.get_secret_value()}"},
    )
