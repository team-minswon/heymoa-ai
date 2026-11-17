"""Postgres 엔진과 트랜잭션 관문을 여는 연결입니다."""

from contextlib import AsyncExitStack

from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.connections import Connection
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

__all__ = ["DatabaseConnection"]


class DatabaseConnection(Connection):
    runner: TransactionRunner

    def __init__(self, settings: DatabaseSettings) -> None:
        self._settings = settings

    async def open(self, stack: AsyncExitStack) -> None:
        engine = create_engine(self._settings.url, echo=self._settings.echo)
        stack.callback(engine.dispose)
        self.runner = TransactionRunner(engine, OtelTransactionMetrics())
