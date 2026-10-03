"""트랜잭션 경계가 실제 Postgres 에서 약속대로 도는지 — 방식 · 태그 · 연결 점유 · 취소 · 합류 · 오류 번역."""

import asyncio
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import cast

import pytest
from sqlalchemy import Engine, text
from sqlalchemy import create_engine as create_sqlalchemy_engine
from sqlalchemy.exc import DBAPIError, InternalError, ProgrammingError
from sqlalchemy.pool import QueuePool

from heymoa.application.interfaces.storage import (
    StorageConflictError,
    StorageTimeoutError,
    StorageUnavailableError,
)
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    SERIALIZABLE,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import (
    TransactionResult,
    TransactionRunner,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Reports:
    waits: list[str] = field(default_factory=list)
    holds: list[tuple[str, float]] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    outcomes: list[TransactionResult] = field(default_factory=list)
    held_outcomes: list[TransactionResult] = field(default_factory=list)

    def report_wait(self, method: str, seconds: float, outcome: TransactionResult) -> None:
        self.waits.append(method)
        self.outcomes.append(outcome)

    def report_hold(self, method: str, seconds: float, outcome: TransactionResult) -> None:
        self.holds.append((method, seconds))
        self.held_outcomes.append(outcome)

    def report_error(self, method: str, error: str) -> None:
        self.errors.append((method, error))


@pytest.fixture
def engine(migrated: str) -> Iterator[Engine]:
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS gateway_probe (id int PRIMARY KEY)"))
        conn.execute(text("TRUNCATE gateway_probe"))
    yield engine
    engine.dispose()


@pytest.fixture
def narrow(engine: Engine, migrated: str) -> Iterator[Engine]:
    """연결 하나짜리 풀입니다. 두 번째 트랜잭션은 자리를 기다립니다."""
    narrow = create_sqlalchemy_engine(migrated, pool_size=1, max_overflow=0, pool_timeout=0.2)
    yield narrow
    narrow.dispose()


@pytest.fixture
def reports() -> Reports:
    return Reports()


class Probe(BaseDao):
    @transactional(READ_ONLY)
    def read_setting(self, name: str) -> str:
        return str(current_session().scalar(text(f"SELECT current_setting('{name}')")))

    @transactional(READ_ONLY)
    def write_in_read_only(self) -> None:
        current_session().execute(text("INSERT INTO gateway_probe VALUES (1)"))

    @transactional(SERIALIZABLE)
    def isolation(self) -> str:
        return str(current_session().scalar(text("SHOW transaction_isolation")))

    @transactional()
    def insert(self, value: int) -> None:
        current_session().execute(text("INSERT INTO gateway_probe VALUES (:v)"), {"v": value})

    @transactional()
    def insert_twice_then_fail(self) -> None:
        Probe.insert.inline(self, 10)  # type: ignore[attr-defined]
        Probe.insert.inline(self, 11)  # type: ignore[attr-defined]
        raise RuntimeError("두 쓰기 뒤에 터집니다")

    @transactional(READ_ONLY)
    def count(self) -> int:
        return int(current_session().scalar(text("SELECT count(*) FROM gateway_probe")) or 0)

    @transactional()
    def compute_then_query(self, seconds: float) -> None:
        time.sleep(seconds)
        current_session().execute(text("SELECT 1"))

    @transactional()
    def sleep_in_db(self, seconds: float) -> None:
        current_session().execute(text("SELECT pg_sleep(:s)"), {"s": seconds})

    @transactional()
    def slow_under_timeout(self) -> None:
        current_session().execute(text("SET LOCAL statement_timeout = 50"))
        current_session().execute(text("SELECT pg_sleep(1)"))

    @transactional()
    def broken_with(self, value: str) -> None:
        current_session().execute(text("SELEC :value"), {"value": value})

    @transactional()
    def broken_sql(self) -> None:
        current_session().execute(text("SELEC 1"))


async def test_읽기_전용_경계_안의_쓰기는_DB_가_막고_번역하지_않습니다(
    engine: Engine, reports: Reports
) -> None:
    with pytest.raises(InternalError):
        await Probe(TransactionRunner(engine, reports)).write_in_read_only()


async def test_격리_수준은_설정값대로_걸립니다(engine: Engine, reports: Reports) -> None:
    assert await Probe(TransactionRunner(engine, reports)).isolation() == "serializable"


async def test_DB_에는_서비스_이름_하나로_보입니다(engine: Engine, reports: Reports) -> None:
    """저장소는 누가 쓰는지 모릅니다. 쓰는 쪽은 지표의 메서드 이름으로 갈립니다."""
    assert (
        await Probe(TransactionRunner(engine, reports)).read_setting("application_name")
        == "heymoa-ai"
    )


async def test_쓰기_뒤의_읽기_전용도_쓰기를_막습니다(narrow: Engine, reports: Reports) -> None:
    database = TransactionRunner(narrow, reports)
    await Probe(database).insert(1)

    with pytest.raises(DBAPIError):
        await Probe(database).write_in_read_only()


async def test_읽기_전용_뒤의_쓰기는_통과합니다(narrow: Engine, reports: Reports) -> None:
    """읽기 전용은 그 트랜잭션에만 겁니다. 연결에 남으면 다음 쓰기가 막힙니다."""
    database = TransactionRunner(narrow, reports)
    await Probe(database).count()
    await Probe(database).insert(2)

    assert await Probe(database).count() == 1


async def test_쿼리_전_계산은_연결을_쥐지_않습니다(engine: Engine, reports: Reports) -> None:
    await Probe(TransactionRunner(engine, reports)).compute_then_query(0.3)
    assert reports.holds[-1][1] < 0.2


async def test_점유_시간은_목적과_메서드_이름으로_남습니다(
    engine: Engine, reports: Reports
) -> None:
    await Probe(TransactionRunner(engine, reports)).count()
    assert reports.holds[-1][0] == "Probe.count"


async def test_경계_안에서_부른_다른_경계_메서드는_같은_트랜잭션에_합류합니다(
    engine: Engine, reports: Reports
) -> None:
    probe = Probe(TransactionRunner(engine, reports))
    with pytest.raises(RuntimeError):
        await probe.insert_twice_then_fail()
    assert await probe.count() == 0


async def test_취소하면_DB_에서_쿼리가_끊기고_연결이_돌아옵니다(
    engine: Engine, reports: Reports
) -> None:
    task = asyncio.create_task(Probe(TransactionRunner(engine, reports)).sleep_in_db(5))
    await asyncio.sleep(0.5)
    task.cancel()
    started = time.perf_counter()
    with pytest.raises(asyncio.CancelledError):
        await task
    with engine.connect() as conn:
        sleeping = conn.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity WHERE query LIKE 'SELECT pg_sleep%' AND state = 'active'"
            )
        )
    assert (time.perf_counter() - started, sleeping, cast(QueuePool, engine.pool).checkedout()) < (
        2.0,
        1,
        2,
    )


async def test_취소된_호출은_취소로_셉니다(engine: Engine, reports: Reports) -> None:
    """취소를 성공으로 세면 지연 분포와 성공률이 거짓이 됩니다."""
    task = asyncio.create_task(Probe(TransactionRunner(engine, reports)).sleep_in_db(5))
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert (reports.outcomes[-1], reports.held_outcomes[-1]) == (
        TransactionResult.CANCELLED,
        TransactionResult.CANCELLED,
    )


async def test_실패한_호출은_실패로_셉니다(engine: Engine, reports: Reports) -> None:
    with pytest.raises(RuntimeError):
        await Probe(TransactionRunner(engine, reports)).insert_twice_then_fail()

    assert (reports.outcomes[-1], reports.held_outcomes[-1]) == (
        TransactionResult.FAILURE,
        TransactionResult.FAILURE,
    )


async def test_유일성_위반은_충돌로_번역됩니다(engine: Engine, reports: Reports) -> None:
    probe = Probe(TransactionRunner(engine, reports))
    await probe.insert(1)
    with pytest.raises(StorageConflictError):
        await probe.insert(1)


async def test_쿼리_상한을_넘으면_시간_초과로_번역됩니다(engine: Engine, reports: Reports) -> None:
    with pytest.raises(StorageTimeoutError):
        await Probe(TransactionRunner(engine, reports)).slow_under_timeout()


async def test_DB_에_닿지_못하면_사용_불가로_번역됩니다(reports: Reports) -> None:
    unreachable = create_engine("postgresql+psycopg://heymoa:heymoa@127.0.0.1:1/none")
    with pytest.raises(StorageUnavailableError):
        await Probe(TransactionRunner(unreachable, reports)).count()


async def test_그대로_올린_DB_오류는_바인드_값을_싣지_않습니다(
    engine: Engine, reports: Reports
) -> None:
    """버그로 올라간 오류의 문자열은 도구 오류 · 추적에 남습니다. 값에는 질의와 전사 본문이 실립니다."""
    with pytest.raises(ProgrammingError) as caught:
        await Probe(TransactionRunner(engine, reports)).broken_with("결제 실패율 4% 논의")

    assert "결제" not in str(caught.value)


async def test_우리_코드의_문법_오류는_번역하지_않고_그대로_올립니다(
    engine: Engine, reports: Reports
) -> None:
    with pytest.raises(ProgrammingError):
        await Probe(TransactionRunner(engine, reports)).broken_sql()


async def test_번역한_오류는_목적_메서드_이름과_함께_셉니다(
    engine: Engine, reports: Reports
) -> None:
    probe = Probe(TransactionRunner(engine, reports))
    await probe.insert(2)
    with pytest.raises(StorageConflictError):
        await probe.insert(2)
    assert reports.errors[-1] == ("Probe.insert", "StorageConflictError")


class _SerializationFailureError(Exception):
    sqlstate = "40001"


async def test_직렬화_실패는_설정한_횟수만큼_처음부터_다시_합니다(
    engine: Engine, reports: Reports
) -> None:
    attempts: list[int] = []

    def work() -> int:
        attempts.append(1)
        if len(attempts) < 3:
            raise DBAPIError("SELECT 1", {}, _SerializationFailureError())
        return len(attempts)

    database = TransactionRunner(engine, reports)
    assert await database.run(work, SERIALIZABLE, "work") == 3


async def test_재시도_끝에_성공한_호출은_성공_하나로_셉니다(
    engine: Engine, reports: Reports
) -> None:
    """시도마다 따로 세면 성공한 호출이 실패로도 집계됩니다."""
    attempts: list[int] = []

    def work() -> None:
        current_session().execute(text("SELECT 1"))
        attempts.append(1)
        if len(attempts) < 3:
            raise DBAPIError("SELECT 1", {}, _SerializationFailureError())

    await TransactionRunner(engine, reports).run(work, SERIALIZABLE, "work")

    assert reports.held_outcomes == [TransactionResult.SUCCESS]


async def test_직렬화_실패가_설정한_재시도를_다_쓰면_충돌로_멈춥니다(
    engine: Engine, reports: Reports
) -> None:
    attempts: list[int] = []

    def work() -> None:
        attempts.append(1)
        raise DBAPIError("SELECT 1", {}, _SerializationFailureError())

    with pytest.raises(StorageConflictError):
        await TransactionRunner(engine, reports).run(work, SERIALIZABLE, "work")
    assert len(attempts) == SERIALIZABLE.serialization_retries + 1


async def test_풀이_연결을_내주지_못하면_사용_불가로_번역됩니다(
    narrow: Engine, reports: Reports
) -> None:
    with narrow.connect(), pytest.raises(StorageUnavailableError):
        await Probe(TransactionRunner(narrow, reports)).count()


async def test_자리를_기다리다_취소된_쓰기는_DB_에_남지_않습니다(
    narrow: Engine, reports: Reports
) -> None:
    """풀이 꽉 찬 채 취소된 호출이 앞 일과 제 일을 다 기다린 뒤에야 돌아오고, 취소한 쓰기가 남습니다."""
    probe = Probe(TransactionRunner(narrow, reports))
    holder = asyncio.create_task(probe.sleep_in_db(1))
    await asyncio.sleep(0.2)
    queued = asyncio.create_task(probe.insert(7))
    await asyncio.sleep(0.1)
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued
    await holder

    assert await probe.count() == 0


def test_연결은_조용히_버려진_소켓을_끊는_설정을_답니다(engine: Engine) -> None:
    """빠지면 죽은 소켓에 쓴 쿼리가 TCP 재전송이 끝날 때까지 약 16분 매달립니다(APP-250)."""
    with engine.connect() as conn:
        dsn = conn.connection.driver_connection.info.dsn  # type: ignore[union-attr]
    assert {"keepalives_idle=30", "tcp_user_timeout=10000"} <= set(dsn.split())
