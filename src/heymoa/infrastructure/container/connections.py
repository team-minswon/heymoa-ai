"""외부 의존성을 열고 닫습니다."""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import httpx
import redis.asyncio as valkey

from heymoa.infrastructure.container.adapters import (
    build_embeddings_source,
    build_gateway_client,
    build_judge_client,
    build_server_client,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.injection import Registry, RegistryBuilder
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
    """DB·httpx·Valkey 를 열고, 연 자리에서 닫기를 걸어 둡니다. 나갈 때 연 역순으로 닫습니다.

    중간에 하나가 실패해도 앞서 연 것만 닫힙니다. 임베딩·판정·웹 검색 요청은 벌마다 풀을 만들어서
    여기서 한 벌씩 엽니다.
    """
    async with AsyncExitStack() as stack:
        engine = create_engine(settings.database.url, echo=settings.database.echo)
        stack.callback(engine.dispose)
        database = TransactionRunner(engine, OtelTransactionMetrics())
        embedding_http = await stack.enter_async_context(httpx.AsyncClient())
        embedding_sync_http = stack.enter_context(httpx.Client())
        embeddings = build_embeddings_source(
            settings, policy, http=embedding_http, sync_http=embedding_sync_http
        )
        builder = RegistryBuilder()
        builder.singleton(TransactionRunner, database)
        builder.singleton(Embeddings, embeddings)
        registry = builder.build()
        cost_ledger = CostLedger()
        judge_http = build_judge_client(settings, policy)
        if judge_http is not None:
            await stack.enter_async_context(judge_http)
        stream = create_valkey(settings.stream)
        stack.push_async_callback(stream.aclose)
        yield Connections(
            registry=registry,
            server=await stack.enter_async_context(build_server_client(settings.server)),
            embeddings=embeddings,
            judge_http=judge_http,
            web_http=await stack.enter_async_context(httpx.AsyncClient()),
            model_http=await stack.enter_async_context(
                build_gateway_http_client(
                    settings.llm.base_url, policy.gateway.request_timeout_seconds, cost_ledger
                )
            ),
            cost_ledger=cost_ledger,
            stream=stream,
        )


async def verify_standard(settings: Settings, policies: Policies, embeddings: Embeddings) -> None:
    """설정이 게이트웨이와 맞는지 봅니다. 어긋나면 여기서 기동이 끝납니다.

    첫 회의에서 드러나면 그때는 이미 사용자가 기다리고 있습니다.
    """
    async with build_gateway_client(settings, policies) as client:
        await verify_gateway(policies.call_sites(), policies.gateway, HttpGatewayEndpoints(client))
    await verify_embeddings(embeddings)
