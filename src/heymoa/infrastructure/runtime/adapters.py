from collections.abc import Mapping
from typing import Any

from heymoa.application.interfaces.prompts import PromptLookup
from heymoa.application.interfaces.search.transcript_search import TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy
from heymoa.application.policies.runtime import AnalysisQueuePolicy
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.prompts.db_source import DbPrompts
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.observability.model.prompts import PromptSourceObserver
from heymoa.infrastructure.persistence.search import (
    FusedTranscriptReader,
    ProposalIndexDao,
    ProposalSearchDao,
    TranscriptIndexDao,
    TranscriptTrigramDao,
    TranscriptVectorDao,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.policies.retrieval import TRANSCRIPT_SEARCH

__all__ = [
    "build_proposal_index",
    "build_proposal_search",
    "build_host_of",
    "build_index",
    "build_prompts",
    "build_search",
    "build_async_sqs_client",
    "sqs_client_config",
    "build_sqs_client",
]


def build_index(registry: Registry) -> TranscriptIndexDao:
    return registry.get(TranscriptIndexDao)


def build_proposal_index(policies: Policies, registry: Registry) -> ProposalIndexDao:
    """명제 색인 어댑터를 만듭니다. 선별의 읽기와 피드의 쓰기가 같이 씁니다."""
    return registry.create(ProposalIndexDao, revival_batches=policies.indexing.revival_batches)


def build_proposal_search(
    registry: Registry,
    policy: TranscriptSearchPolicy = TRANSCRIPT_SEARCH,
) -> ProposalSearchDao:
    """채팅이 명제를 뜻으로 찾는 검색을 만듭니다. 표면 축 문턱은 전사 검색과 같은 값을 씁니다."""
    return registry.create(ProposalSearchDao, threshold=policy.trigram_threshold)


def build_search(
    registry: Registry,
    policy: TranscriptSearchPolicy = TRANSCRIPT_SEARCH,
) -> TranscriptReader:
    """정책이 고른 축만 조립합니다. 둘 이상이면 RRF 로 합칩니다."""
    lanes: list[TranscriptReader] = []
    for channel in policy.lanes:
        if channel is RetrievalChannel.VECTOR:
            lanes.append(registry.get(TranscriptVectorDao))
        else:
            lanes.append(registry.create(TranscriptTrigramDao, threshold=policy.trigram_threshold))
    if len(lanes) == 1:
        return lanes[0]
    return FusedTranscriptReader(lanes, policy.rrf_k)


def build_prompts(
    versions: PromptLookup, fallbacks: Mapping[str, str], *, prefix: str = ""
) -> PromptSource:
    """DB 의 활성 버전을 읽는 프롬프트 원천을 만듭니다. 활성 버전이 없거나 DB 를 못 읽으면 yml 을 씁니다."""
    return DbPrompts(versions, fallbacks, PromptSourceObserver(), prefix=prefix)


def build_host_of(url: str) -> str:
    """접속 주소에서 `@` 뒤의 호스트만 남깁니다."""
    return url.rsplit("@", 1)[-1]


def build_sqs_client(region: str | None) -> Any:
    """동기 SQS 클라이언트를 만듭니다."""
    import boto3

    return boto3.client("sqs", region_name=region or None)


def build_async_sqs_client(region: str | None, policy: AnalysisQueuePolicy) -> Any:
    """`async with` 로 여는 aioboto3 SQS 클라이언트를 만듭니다. 분석 큐 소비자가 씁니다."""
    import aioboto3

    return aioboto3.Session().client(
        "sqs", region_name=region or None, config=sqs_client_config(policy)
    )


def sqs_client_config(policy: AnalysisQueuePolicy) -> Any:
    """호출마다 연결 · 읽기 시한과 시도 횟수를 거는 SQS 클라이언트 설정을 만듭니다."""
    from aiobotocore.config import AioConfig

    return AioConfig(
        connect_timeout=policy.connect_timeout_seconds,
        read_timeout=policy.read_timeout_seconds,
        retries={"total_max_attempts": policy.max_attempts, "mode": "standard"},
    )
