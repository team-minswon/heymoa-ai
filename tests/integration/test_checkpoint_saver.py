"""자체 checkpoint 저장기 — 공식 적합성, 공식 저장기와의 상호 재개, 동시 쓰기.

적합성 묶음은 저장기 하나가 순서대로 쓰는 경우만 봅니다. 잠금을 없앤 자리(같은 checkpoint 에 task 마다
동시에 오는 `aput_writes`, thread 여럿의 동시 실행)는 여기서 따로 봅니다.
"""

import asyncio
import operator
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, TypedDict

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.conformance import checkpointer_test, validate
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import Engine, event, func, select

from heymoa.application.dto.turn_lease import CURRENT_TURN_LEASE, TurnLease
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.persistence.checkpoints.checkpoint_reads import _any_of
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import (
    PgCheckpointSaver,
)
from heymoa.infrastructure.persistence.checkpoints.records import (
    CheckpointBlobRecord,
    CheckpointWriteRecord,
)
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class _Reports:
    def report_wait(self, *_: Any) -> None: ...

    def report_hold(self, *_: Any) -> None: ...

    def report_error(self, *_: Any) -> None: ...


@pytest.fixture
def engine(checkpoint_db: str) -> Iterator[Engine]:
    engine = create_engine(checkpoint_db)
    yield engine
    engine.dispose()


@pytest.fixture
def saver(engine: Engine) -> PgCheckpointSaver:
    return PgCheckpointSaver(TransactionRunner(engine, _Reports()))


@asynccontextmanager
async def _official(url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """공식 저장기입니다. 풀이 시험과 같은 이벤트 루프에서 열리도록 시험 안에서 엽니다."""
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        url.replace("postgresql+psycopg://", "postgresql://", 1),
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await pool.open()
    try:
        yield AsyncPostgresSaver(pool)
    finally:
        await pool.close()


class _State(TypedDict):
    log: Annotated[list[str], operator.add]
    approved: str


def _graph(saver: Any, *, ask: bool = False) -> Any:
    """a → (b, c 병렬) → d. `ask` 면 d 가 승인을 기다립니다."""
    graph = StateGraph(_State)
    graph.add_node("a", lambda _: {"log": ["a"]})
    graph.add_node("b", lambda _: {"log": ["b"]})
    graph.add_node("c", lambda _: {"log": ["c"]})

    graph.add_node(
        "d",
        (lambda _: {"log": ["d"], "approved": interrupt({"ask": "ok?"})})
        if ask
        else (lambda _: {"log": ["d"]}),
    )
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("a", "c")
    graph.add_edge(["b", "c"], "d")
    graph.add_edge("d", END)
    return graph.compile(checkpointer=saver)


def _thread() -> RunnableConfig:
    return {"configurable": {"thread_id": f"t-{uuid.uuid4()}"}}


async def test_공식_적합성_기본_항목을_통과합니다(saver: PgCheckpointSaver) -> None:
    @checkpointer_test(name="pg")
    async def factory() -> AsyncIterator[PgCheckpointSaver]:
        yield saver

    report = await validate(factory)

    assert report.passed_all_base()


async def test_공식_저장기가_멈춘_승인을_이어받아_끝냅니다(
    saver: PgCheckpointSaver, checkpoint_db: str
) -> None:
    config = _thread()
    async with _official(checkpoint_db) as official:
        await _graph(official, ask=True).ainvoke({"log": []}, config)

    finished = await _graph(saver, ask=True).ainvoke(Command(resume="yes"), config)

    assert (finished["approved"], sorted(finished["log"])) == ("yes", ["a", "b", "c", "d"])


async def test_자체_저장기가_멈춘_승인을_공식_저장기가_이어받습니다(
    saver: PgCheckpointSaver, checkpoint_db: str
) -> None:
    config = _thread()
    await _graph(saver, ask=True).ainvoke({"log": []}, config)

    async with _official(checkpoint_db) as official:
        finished = await _graph(official, ask=True).ainvoke(Command(resume="no"), config)

    assert (finished["approved"], sorted(finished["log"])) == ("no", ["a", "b", "c", "d"])


async def test_두_저장기가_같은_이력을_똑같이_읽습니다(
    saver: PgCheckpointSaver, checkpoint_db: str
) -> None:
    config = _thread()
    async with _official(checkpoint_db) as official:
        await _graph(official, ask=True).ainvoke({"log": []}, config)
        theirs = [
            (t.checkpoint, t.metadata, t.pending_writes) async for t in official.alist(config)
        ]
    ours = [(t.checkpoint, t.metadata, t.pending_writes) async for t in saver.alist(config)]

    assert ours == theirs


async def test_같은_checkpoint_에_task_여럿이_동시에_써도_빠지지_않습니다(
    saver: PgCheckpointSaver, engine: Engine
) -> None:
    config = _thread()
    await _graph(saver).ainvoke({"log": []}, config)
    head = await saver.aget_tuple(config)
    assert head is not None
    target: RunnableConfig = {"configurable": {**head.config["configurable"]}}

    await asyncio.gather(
        *(saver.aput_writes(target, [("log", [f"t{i}"]), ("x", i)], f"task-{i}") for i in range(8))
    )

    with engine.connect() as conn:
        written = conn.scalar(
            select(func.count())
            .select_from(CheckpointWriteRecord)
            .where(CheckpointWriteRecord.checkpoint_id == head.checkpoint["id"])
        )
    assert written == 16


async def test_thread_여럿을_동시에_돌려도_각자의_상태가_온전합니다(
    saver: PgCheckpointSaver,
) -> None:
    graph = _graph(saver)
    configs = [_thread() for _ in range(32)]

    await asyncio.gather(*(graph.ainvoke({"log": []}, config) for config in configs))
    heads = [await saver.aget_tuple(config) for config in configs]

    assert all(
        head is not None
        and sorted(head.checkpoint["channel_values"]["log"]) == ["a", "b", "c", "d"]
        for head in heads
    )


async def test_thread_를_지우면_다시_읽히지_않습니다(saver: PgCheckpointSaver) -> None:
    config = _thread()
    await _graph(saver).ainvoke({"log": []}, config)

    await saver.adelete_thread(config["configurable"]["thread_id"])

    assert await saver.aget_tuple(config) is None


async def test_이력을_읽는_질의_수는_checkpoint_수와_상관없습니다(
    saver: PgCheckpointSaver, engine: Engine
) -> None:
    """checkpoint 마다 blob · 쓰기를 다시 읽으면 이력이 길수록 연결을 오래 쥡니다."""
    config = _thread()
    await _graph(saver).ainvoke({"log": []}, config)
    sent: list[str] = []

    def count(*args: Any) -> None:
        if "checkpoint" in args[2]:
            sent.append(args[2])

    event.listen(engine, "before_cursor_execute", count)
    try:
        history = [t async for t in saver.alist(config)]
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert (len(history) > 3, len(sent)) == (True, 3)


def test_키를_바인드_상한보다_많이_묶어_읽어도_됩니다(engine: Engine) -> None:
    """키마다 바인드 인자를 만들면 4열 키 1만 6천여 개에서 Postgres 상한(65,535)을 넘습니다."""
    blob = CheckpointBlobRecord
    keys = [("t", "", f"channel-{index}", "1") for index in range(20_000)]
    statement = select(blob.channel).where(
        _any_of((blob.thread_id, blob.checkpoint_ns, blob.channel, blob.version), keys)
    )

    with engine.connect() as connection:
        assert connection.execute(statement).all() == []


_SLOW_SERDE = 0.2


class _Holds:
    def __init__(self) -> None:
        self.seconds: list[float] = []

    def report_wait(self, *_: Any) -> None: ...

    def report_hold(self, _method: str, seconds: float, *_: Any) -> None:
        self.seconds.append(seconds)

    def report_error(self, *_: Any) -> None: ...


async def test_직렬화가_무거워도_연결을_쥔_시간에는_들지_않습니다(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """상태를 바이트로 바꾸는 일이 트랜잭션 안에 있으면 큰 대화 하나가 풀의 연결을 붙잡습니다."""
    holds = _Holds()
    saver = PgCheckpointSaver(TransactionRunner(engine, holds))
    dumps, loads = saver.serde.dumps_typed, saver.serde.loads_typed

    def slow_dumps(value: Any) -> Any:
        time.sleep(_SLOW_SERDE)
        return dumps(value)

    def slow_loads(value: Any) -> Any:
        time.sleep(_SLOW_SERDE)
        return loads(value)

    monkeypatch.setattr(saver.serde, "dumps_typed", slow_dumps)
    monkeypatch.setattr(saver.serde, "loads_typed", slow_loads)
    config = _thread()
    await _graph(saver).ainvoke({"log": [], "approved": ""}, config)
    await saver.aget_tuple(config)

    assert max(holds.seconds) < _SLOW_SERDE


@pytest.mark.parametrize("state", ["takeover", "closed", "lost", "expired"])
async def test_이전_실행의_체크포인트_쓰기는_DB에_남지_않습니다(
    saver: PgCheckpointSaver, engine: Engine, state: str
) -> None:
    chat = f"fence-{uuid.uuid4()}"
    lease = TurnLease(chat, "turn", "old", time.monotonic() + 10)
    fence = PgTurnFence(saver.database)
    await fence.claim(lease)
    if state == "takeover":
        await fence.claim(TurnLease(chat, "new-turn", "new", time.monotonic() + 10))
    elif state == "closed":
        lease.closed = True
    elif state == "lost":
        lease.lost = True
    else:
        lease.valid_until = time.monotonic() - 1
    context = CURRENT_TURN_LEASE.set(lease)
    try:
        with pytest.raises(DomainError):
            await saver.aput_writes(
                {"configurable": {"thread_id": chat, "checkpoint_ns": "", "checkpoint_id": "cp"}},
                [("log", "must-not-persist")],
                "task",
            )
    finally:
        CURRENT_TURN_LEASE.reset(context)
    with engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(CheckpointWriteRecord)
                .where(CheckpointWriteRecord.thread_id == chat)
            )
            == 0
        )


async def test_체크포인트_INSERT_후_임대를_잃으면_커밋이_롤백됩니다(
    saver: PgCheckpointSaver, engine: Engine
) -> None:
    chat = f"commit-{uuid.uuid4()}"
    lease = TurnLease(chat, "turn", "owner", time.monotonic() + 10)
    await PgTurnFence(saver.database).claim(lease)

    def lose_after_insert(
        connection: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        if statement.startswith("INSERT INTO checkpoint_writes"):
            lease.lost = True

    event.listen(engine, "after_cursor_execute", lose_after_insert)
    context = CURRENT_TURN_LEASE.set(lease)
    try:
        with pytest.raises(DomainError):
            await saver.aput_writes(
                {"configurable": {"thread_id": chat, "checkpoint_ns": "", "checkpoint_id": "cp"}},
                [("log", "must-rollback")],
                "task",
            )
    finally:
        CURRENT_TURN_LEASE.reset(context)
        event.remove(engine, "after_cursor_execute", lose_after_insert)
    with engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(CheckpointWriteRecord)
                .where(CheckpointWriteRecord.thread_id == chat)
            )
            == 0
        )
