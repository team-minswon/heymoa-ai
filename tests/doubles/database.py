"""시험용 DB 관문. 운영과 같은 동기 엔진 · 같은 경계를 쓰고 관측만 버립니다."""

from typing import Any

from heymoa.infrastructure.injection import Registry, RegistryBuilder
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embeddings import Embeddings

__all__ = ["database_for", "registry_for"]


class _Silent:
    def report_wait(self, *_: Any) -> None: ...

    def report_hold(self, *_: Any) -> None: ...

    def report_error(self, *_: Any) -> None: ...


def database_for(url: str) -> TransactionRunner:
    return TransactionRunner(create_engine(url), _Silent())


def registry_for(database: TransactionRunner, embeddings: Any) -> Registry:
    """조립과 같은 두 싱글턴(DB 관문 · 임베딩 원천)을 든 등록기입니다."""
    builder = RegistryBuilder()
    builder.singleton(TransactionRunner, database)
    builder.singleton(Embeddings, embeddings)
    return builder.build()
