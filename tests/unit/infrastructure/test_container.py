"""워커를 어떻게 띄우고 끄는가."""

import asyncio
from typing import Any

from heymoa.infrastructure.container.workers import WorkerSupervisor
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.policies.loading import load_policies

POLICIES = load_policies()


class _Worker:
    """취소될 때까지 돌고, 멈춘 순서를 적습니다."""

    def __init__(self, name: str = "", stopped: list[str] | None = None) -> None:
        self._name = name
        self._stopped = stopped if stopped is not None else []
        self.cancelled = False

    async def run(self) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            self._stopped.append(self._name)
            raise


class _Broken:
    async def run(self) -> None:
        raise RuntimeError("배경 태스크 실패")


class _Drainer:
    """받기를 멈추라는 말을 들으면 마감하고 돌아옵니다."""

    def __init__(self, order: list[str], *, fails: bool = False) -> None:
        self._order = order
        self._fails = fails
        self._stop = asyncio.Event()

    def stop_intake(self) -> None:
        self._order.append("stop_intake")
        self._stop.set()

    async def run(self) -> None:
        await self._stop.wait()
        self._order.append("drained")
        if self._fails:
            raise RuntimeError("마감 실패")


async def test_배경_워커를_등록한_순서로_취소합니다() -> None:
    stopped: list[str] = []
    workers = WorkerSupervisor()
    workers.add(_Worker("first", stopped), "first")
    workers.add(_Worker("audit", stopped), "audit")

    async with workers.running():
        await asyncio.sleep(0)

    assert stopped == ["first", "audit"]


async def test_이미_죽은_워커가_나머지_정리를_막지_않습니다() -> None:
    audit = _Worker()
    workers = WorkerSupervisor()
    workers.add(_Broken(), "broken")
    workers.add(audit, "audit")

    async with workers.running():
        await asyncio.sleep(0)

    assert audit.cancelled


async def test_마감하는_워커는_받기_중단을_먼저_받고_마감한_뒤_돌아옵니다() -> None:
    order: list[str] = []
    workers = WorkerSupervisor()
    workers.add_draining(_Drainer(order), "turns")

    async with workers.running():
        await asyncio.sleep(0)

    assert order == ["stop_intake", "drained"]


async def test_마감이_실패해도_다른_마감과_취소가_진행됩니다() -> None:
    order: list[str] = []
    other = _Worker()
    workers = WorkerSupervisor()
    workers.add(other, "other")
    workers.add_draining(_Drainer(order, fails=True), "broken")
    workers.add_draining(_Drainer(order), "turns")

    async with workers.running():
        await asyncio.sleep(0)

    assert (order.count("drained"), other.cancelled) == (2, True)


def _consumer(client: Any, handler: Any, *, label: str = "회의 분석") -> Any:
    from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

    return AnalysisQueueConsumer(
        client.open,
        client.queue,
        handler,
        workers=1,
        event_type="MEETING_ANALYSIS_REQUESTED",
        label=label,
        observer=QueueConsumerObserver(),
        queue_policy=POLICIES.analysis_queue,
    )


async def test_꺼질_때_처리_중인_회의_분석을_마치고_나머지는_곧바로_끕니다() -> None:
    """분석을 곧바로 취소하면 재배달로 처음부터 다시 돌고, 나머지를 미루면 lease 를 못 놓고 죽습니다."""
    from tests.unit.infrastructure.test_analysis_queue_consumer import (
        FakeSqs,
        Handler,
        _body,
        _settle,
    )

    client = FakeSqs(_body("a"))
    handler = Handler()
    other = _Worker()
    workers = WorkerSupervisor()
    workers.add(other, "other")
    workers.add_draining(_consumer(client, handler), "analysis-queue")
    running = workers.running()
    await running.__aenter__()
    await _settle()

    shutdown = asyncio.create_task(running.__aexit__(None, None, None))
    await _settle()
    assert other.cancelled and not client.deleted, "나머지를 끄는 동안에도 분석은 돕니다"
    handler.gate("a").set()
    await asyncio.wait_for(shutdown, 5)

    assert client.deleted == ["r0"]


async def test_종료_대기가_취소돼도_마감하던_워커를_회수합니다() -> None:
    """남기면 연결을 닫은 뒤에도 워커가 그 연결을 씁니다."""
    stuck = _Worker()

    class _Stuck:
        def stop_intake(self) -> None:
            pass

        async def run(self) -> None:
            await stuck.run()

    workers = WorkerSupervisor()
    workers.add_draining(_Stuck(), "stuck")
    running = workers.running()
    await running.__aenter__()
    await asyncio.sleep(0)

    shutdown = asyncio.create_task(running.__aexit__(None, None, None))
    await asyncio.sleep(0)
    shutdown.cancel()
    await asyncio.gather(shutdown, return_exceptions=True)

    assert stuck.cancelled


async def test_분석_소비자_둘을_함께_멈추고_둘_다_끝나길_기다립니다() -> None:
    """회의·프로젝트 소비자가 각자 일꾼으로 돕니다. 어느 쪽도 취소해 버리지 않고 끝내게 합니다."""
    from tests.unit.infrastructure.test_analysis_queue_consumer import (
        FakeSqs,
        Handler,
        _body,
        _settle,
    )

    clients = {"meeting": FakeSqs(_body("a")), "project": FakeSqs(queue="heymoa-project-analysis")}
    handlers = {"meeting": Handler(), "project": Handler()}
    consumers = [
        _consumer(clients[kind], handlers[kind], label=kind) for kind in ("meeting", "project")
    ]
    workers = WorkerSupervisor()
    for consumer in consumers:
        workers.add_draining(consumer, "analysis-queue")
    running = workers.running()
    await running.__aenter__()
    await _settle()

    shutdown = asyncio.create_task(running.__aexit__(None, None, None))
    await _settle()
    clients["project"].wake()
    await _settle()
    assert not shutdown.done() and all(c.is_stopped() for c in consumers), "도는 분석을 기다립니다"
    handlers["meeting"].gate("a").set()
    await asyncio.wait_for(shutdown, 5)

    assert clients["meeting"].deleted == ["r0"]


def test_SQS_클라이언트_설정이_정책의_시한과_시도_횟수를_싣는다() -> None:
    """기본값(시도당 60초 · 5회)이면 연장 호출 하나가 5분 매달립니다."""
    from heymoa.infrastructure.container.adapters import sqs_client_config

    queue = POLICIES.analysis_queue
    config = sqs_client_config(queue)

    assert (config.connect_timeout, config.read_timeout, config.retries) == (
        queue.connect_timeout_seconds,
        queue.read_timeout_seconds,
        {"total_max_attempts": queue.max_attempts, "mode": "standard"},
    )


async def test_마감하는_워커가_없어도_배경_워커를_끕니다() -> None:
    """분석 큐를 끈 배포가 이 경로입니다. 빈 목록을 기다리면 종료가 예외로 끝납니다."""
    other = _Worker()
    workers = WorkerSupervisor()
    workers.add(other, "other")

    async with workers.running():
        await asyncio.sleep(0)

    assert other.cancelled
