"""DB 에 닿는 유일한 문입니다. 연결을 빌리는 곳 · 취소 · 오류 번역 · 관측이 여기 모입니다."""

import asyncio
import enum
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import anyio
from anyio import CapacityLimiter
from sqlalchemy import Engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker
from sqlalchemy.pool import QueuePool

from heymoa.infrastructure.persistence.database.errors import (
    SERIALIZATION_FAILURE,
    sqlstate,
    translate,
)
from heymoa.infrastructure.persistence.database.transaction import (
    SESSION,
    Isolation,
    TransactionOptions,
)

__all__ = ["TransactionRunner", "TransactionMetrics", "TransactionResult"]

R = TypeVar("R")


class TransactionResult(enum.StrEnum):
    """경계 호출 하나가 어떻게 끝났나입니다. 취소는 성공도 실패도 아닙니다."""

    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"


class TransactionMetrics(Protocol):
    """경계가 남기는 관측입니다. 구현은 `observability/database.py` 가 그립니다."""

    def report_wait(self, method: str, seconds: float, outcome: TransactionResult) -> None: ...

    def report_hold(self, method: str, seconds: float, outcome: TransactionResult) -> None: ...

    def report_error(self, method: str, error: str) -> None: ...


@dataclass
class _Lease:
    """트랜잭션 하나가 연결을 빌린 기록입니다. 취소할 때 끊을 연결과 점유 시간을 셉니다."""

    tx: TransactionOptions
    method: str
    connection: Any = None
    checked_out_at: float | None = None
    started_at: float | None = None
    held: float | None = None
    """시도마다 연결을 쥔 시간의 합입니다. 직렬화 재시도가 있으면 여러 시도를 더합니다."""
    cancelled: bool = False
    """부른 쪽이 취소했습니다. 아직 시작 전이면 일을 안 하고, 커밋 직전이면 롤백합니다."""


class _AbandonedError(Exception):
    """부른 쪽이 취소한 트랜잭션을 버립니다. 경계 밖으로 나가지 않습니다."""


class TransactionRunner:
    """동기 엔진 하나를 쥐고, 동기 함수를 스레드에서 한 트랜잭션으로 돌립니다.

    연결은 첫 쿼리 때 빌리고 커밋 · 롤백과 함께 돌려줍니다. 읽기 전용 · 격리 · 목적 태그는 연결을 빌리는
    순간(`after_begin`)에 겁니다 — 경계에 들어와 쿼리 전에 하는 계산은 연결을 쥐지 않습니다.
    """

    def __init__(self, engine: Engine, reports: TransactionMetrics) -> None:
        self.engine = engine
        self._reports = reports
        self._sessions = sessionmaker(engine, expire_on_commit=False)
        event.listen(self._sessions, "after_begin", _configure_transaction)
        event.listen(self._sessions, "before_commit", _refuse_abandoned)
        self._threads = CapacityLimiter(_capacity(engine))

    async def run(self, work: Callable[[], R], tx: TransactionOptions, method: str) -> R:
        """`work()` 를 한 트랜잭션으로 돌립니다. 예외면 롤백하고, DB 오류는 우리 저장 오류로 바꿉니다.

        스레드 수는 풀이 내줄 수 있는 연결 수와 같아, 연결을 못 받은 스레드가 쌓이지 않습니다. 취소되면 그
        연결에 쿼리 취소를 보내고, 스레드가 끝나 연결을 돌려줄 때까지 기다린 뒤 취소를 올립니다.
        """
        lease = _Lease(tx, method)
        requested = time.perf_counter()
        job = asyncio.ensure_future(
            anyio.to_thread.run_sync(self._transact, work, lease, limiter=self._threads)
        )
        outcome = TransactionResult.FAILURE
        try:
            try:
                result = await asyncio.shield(job)
            except asyncio.CancelledError:
                outcome = TransactionResult.CANCELLED
                await self._cancel(job, lease)
                raise
            outcome = TransactionResult.SUCCESS
            return result
        except SQLAlchemyError as error:
            translated = translate(error)
            self._reports.report_error(method, type(translated or error).__name__)
            if translated is None:
                raise
            raise translated from error
        finally:
            if lease.started_at is not None:
                self._reports.report_wait(method, lease.started_at - requested, outcome)

    def _transact(self, work: Callable[[], R], lease: _Lease) -> R:
        lease.started_at = time.perf_counter()
        if lease.cancelled:
            raise _AbandonedError
        outcome = TransactionResult.FAILURE
        try:
            result = self._retrying(work, lease)
            outcome = TransactionResult.SUCCESS
            return result
        finally:
            if lease.cancelled:
                outcome = TransactionResult.CANCELLED
            if lease.held is not None:
                # 재시도를 거쳐 성공한 호출은 성공 하나로 셉니다.
                self._reports.report_hold(lease.method, lease.held, outcome)

    def _retrying(self, work: Callable[[], R], lease: _Lease) -> R:
        for attempt in range(lease.tx.serialization_retries + 1):
            try:
                return self._attempt(work, lease)
            except DBAPIError as error:
                retriable = sqlstate(error) == SERIALIZATION_FAILURE
                if not retriable or attempt == lease.tx.serialization_retries:
                    raise
        raise AssertionError("재시도 고리는 반환하거나 올립니다")

    def _attempt(self, work: Callable[[], R], lease: _Lease) -> R:
        session = self._sessions()
        session.info["lease"] = lease
        token = SESSION.set(session)
        try:
            with session, session.begin():
                return work()
        finally:
            SESSION.reset(token)
            if lease.checked_out_at is not None:
                held = time.perf_counter() - lease.checked_out_at
                lease.held = (lease.held or 0.0) + held
            lease.checked_out_at = None
            lease.connection = None

    async def _cancel(self, job: "asyncio.Future[Any]", lease: _Lease) -> None:
        with anyio.CancelScope(shield=True):
            # 진행 중인 쿼리는 끊고, 자리를 기다리거나 쿼리 사이에 있던 일은 커밋하지 않게 표시합니다.
            lease.cancelled = True
            connection = lease.connection
            if connection is not None:
                with suppress(Exception):
                    await anyio.to_thread.run_sync(connection.cancel_safe)
            with suppress(BaseException):
                await job


def _capacity(engine: Engine) -> int:
    """풀이 한 번에 내줄 수 있는 연결 수입니다(쉬는 연결 + 넘침)."""
    pool = engine.pool
    if isinstance(pool, QueuePool):
        return pool.size() + pool._max_overflow  # noqa: SLF001
    return 1


def _refuse_abandoned(session: Session) -> None:
    """취소된 트랜잭션의 커밋을 막습니다. 예외가 커밋을 롤백으로 바꿉니다."""
    if session.info["lease"].cancelled:
        raise _AbandonedError


def _configure_transaction(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    """연결을 빌리는 순간 그 트랜잭션의 방식을 겁니다. Postgres 기본(READ COMMITTED · READ WRITE)이면 아무것도
    보내지 않습니다 — 트랜잭션마다 문장을 보내면 작은 쿼리의 처리량이 깎입니다(APP-862 부하 시험)."""
    lease: _Lease = session.info["lease"]
    lease.checked_out_at = time.perf_counter()
    lease.connection = connection.connection.driver_connection
    modes = []
    if lease.tx.isolation is not Isolation.READ_COMMITTED:
        modes.append(f"ISOLATION LEVEL {lease.tx.isolation}")
    if lease.tx.read_only:
        modes.append("READ ONLY")
    if modes:
        connection.exec_driver_sql("SET TRANSACTION " + " ".join(modes))
