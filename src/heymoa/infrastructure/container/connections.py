"""외부 의존성을 열고 닫습니다."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
import redis.asyncio as valkey

from heymoa.infrastructure.container.adapters import (
    build_embeddings_source,
    build_gateway_client,
    build_server_client,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.live_lanes import (
    build_judge_client,
)
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.cost_tap import CostLedger, build_gateway_http_client
from heymoa.infrastructure.llm.startup import (
    HttpGatewayEndpoints,
    verify_embeddings,
    verify_gateway,
)
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.persistence.valkey import create_valkey
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["Connections", "open_connections", "verify_standard"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Connections:
    """연 외부 의존성입니다. 닫는 것은 `open_connections` 가 합니다."""

    registry: Registry
    server: httpx.AsyncClient
    embeddings: Embeddings
    judge_http: httpx.AsyncClient | None
    web_http: httpx.AsyncClient
    model_http: httpx.AsyncClient
    cost_ledger: CostLedger
    stream: valkey.Redis


@asynccontextmanager
async def open_connections(settings: Settings, policy: Policies) -> AsyncGenerator[Connections]:
    """DB·httpx·Valkey 를 열어 레지스트리에 두고, 나갈 때 닫습니다.

    임베딩·판정·웹 검색 요청은 벌마다 풀을 만들어서 여기서 한 벌씩 엽니다.
    """
    database = TransactionRunner(
        create_engine(settings.database.url, echo=settings.database.echo),
        OtelTransactionMetrics(),
    )
    embedding_http, embedding_sync_http = httpx.AsyncClient(), httpx.Client()
    embeddings = build_embeddings_source(
        settings, policy, http=embedding_http, sync_http=embedding_sync_http
    )
    registry = Registry()
    registry.singleton(TransactionRunner, database)
    registry.singleton(Embeddings, embeddings)
    cost_ledger = CostLedger()
    opened = Connections(
        registry=registry,
        server=build_server_client(settings.server),
        embeddings=embeddings,
        judge_http=build_judge_client(settings, policy),
        web_http=httpx.AsyncClient(),
        model_http=build_gateway_http_client(
            settings.llm.base_url, policy.gateway.request_timeout_seconds, cost_ledger
        ),
        cost_ledger=cost_ledger,
        stream=create_valkey(settings.stream),
    )
    try:
        yield opened
    finally:
        await opened.server.aclose()
        await embedding_http.aclose()
        await opened.web_http.aclose()
        await opened.model_http.aclose()
        embedding_sync_http.close()  # noqa: ASYNC212
        if opened.judge_http is not None:
            await opened.judge_http.aclose()
        await opened.stream.aclose()
        database.engine.dispose()


async def verify_standard(settings: Settings, policies: Policies, embeddings: Embeddings) -> None:
    """설정이 게이트웨이와 맞는지 봅니다. 어긋나면 여기서 기동이 끝납니다.

    첫 회의에서 드러나면 그때는 이미 사용자가 기다리고 있습니다.
    """
    async with build_gateway_client(settings, policies) as client:
        await verify_gateway(policies.call_sites(), policies.gateway, HttpGatewayEndpoints(client))
    await verify_embeddings(embeddings)
