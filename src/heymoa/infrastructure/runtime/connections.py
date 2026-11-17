"""외부 의존성을 차례로 열고, 연 역순으로 닫습니다."""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import httpx
import redis.asyncio as valkey

from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.connections.database import DatabaseConnection
from heymoa.infrastructure.connections.embeddings import EmbeddingConnection
from heymoa.infrastructure.connections.gateway import GatewayConnection
from heymoa.infrastructure.connections.judge import JudgeConnection
from heymoa.infrastructure.connections.server import ServerConnection
from heymoa.infrastructure.connections.valkey import ValkeyConnection
from heymoa.infrastructure.injection import Registry, RegistryBuilder
from heymoa.infrastructure.llm.gateway.cost_tap import CostLedger
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.runtime.config import Settings

__all__ = ["Connections", "open_connections"]


@dataclass(frozen=True, slots=True)
class Connections:
    """열린 외부 의존성 묶음입니다. 닫기는 `open_connections` 가 맡습니다."""

    registry: Registry
    server: httpx.AsyncClient
    embeddings: Embeddings
    judge_http: httpx.AsyncClient | None
    web_http: httpx.AsyncClient
    model_http: httpx.AsyncClient
    cost_ledger: CostLedger
    stream: valkey.Redis
    opened: tuple[Connection, ...]
    """기동 확인 단계가 `check()` 를 부를 목록입니다."""


@asynccontextmanager
async def open_connections(settings: Settings, policy: Policies) -> AsyncGenerator[Connections]:
    """외부 의존성을 차례로 엽니다. 중간에 실패해도 앞서 연 것은 닫힙니다."""
    database = DatabaseConnection(settings.database)
    embeddings = EmbeddingConnection(settings.llm, policy)
    judge = JudgeConnection(settings.llm, policy)
    stream = ValkeyConnection(settings.stream)
    server = ServerConnection(settings.server)
    gateway = GatewayConnection(settings.llm, policy)
    opened = (database, embeddings, judge, stream, server, gateway)
    async with AsyncExitStack() as stack:
        for connection in opened:
            await connection.open(stack)
        yield Connections(
            registry=_registry(database.runner, embeddings.embeddings),
            server=server.client,
            embeddings=embeddings.embeddings,
            judge_http=judge.client,
            web_http=gateway.web_http,
            model_http=gateway.model_http,
            cost_ledger=gateway.cost_ledger,
            stream=stream.client,
            opened=opened,
        )


def _registry(database: TransactionRunner, embeddings: Embeddings) -> Registry:
    builder = RegistryBuilder()
    builder.singleton(TransactionRunner, database)
    builder.singleton(Embeddings, embeddings)
    return builder.build()
