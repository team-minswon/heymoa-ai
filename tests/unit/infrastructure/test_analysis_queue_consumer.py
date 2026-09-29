"""회의 분석 큐 소비자 — 자리를 먼저 잡고 받는다 (APP-751).

가짜 SQS 는 boto3 처럼 **동기**이고, 빈 큐의 long poll 은 **정말 기다립니다.** 시험이
`wake()` 로 「20초가 지났다」를 알려야 빈 응답이 돌아옵니다. 즉시 빈 응답을 주면 루프가
바쁘게 돌아 시험이 끝나지 않습니다(한 번 그렇게 스위트를 죽였습니다).
"""

import asyncio
import json
import logging
import threading
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import anyio
import pytest

from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.services.limited_single_flight import LimitedSingleFlight
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

URL = "https://sqs.local/000/heymoa-meeting-analysis"


class FakeSqs:
    def __init__(self, *bodies: str) -> None:
        self.messages = [
            {"MessageId": f"m{index}", "ReceiptHandle": f"r{index}", "Body": body}
            for index, body in enumerate(bodies)
        ]
        self.receives: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.extended: list[tuple[str, int]] = []
        self.extend_error: Exception | None = None
        self._condition = threading.Condition()
        self._woken = False

    def get_queue_url(self, *, QueueName: str) -> dict[str, str]:  # noqa: N803
        return {"QueueUrl": f"https://sqs.local/000/{QueueName}"}

    def receive_message(self, **kwargs: Any) -> dict[str, Any]:
        with self._condition:
            self.receives.append(kwargs)
            if not self.messages:
                # 메시지가 오거나 시험이 시간을 흘려보낼 때까지 기다립니다.
                self._condition.wait_for(lambda: self.messages or self._woken)
                self._woken = False
            taken = self.messages[: kwargs["MaxNumberOfMessages"]]
            self.messages = self.messages[len(taken) :]
            return {"Messages": taken} if taken else {}

    def wake(self) -> None:
        with self._condition:
            self._woken = True
            self._condition.notify_all()

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        assert QueueUrl == URL
        self.deleted.append(ReceiptHandle)

    def change_message_visibility(
        self,
        *,
        QueueUrl: str,  # noqa: N803
        ReceiptHandle: str,  # noqa: N803
        VisibilityTimeout: int,  # noqa: N803
    ) -> None:
        assert QueueUrl == URL
        if self.extend_error is not None:
            raise self.extend_error
        self.extended.append((ReceiptHandle, VisibilityTimeout))


class Lock(SingleFlight):
    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield True


def _body(request_id: str) -> str:
    return json.dumps(
        {
            "eventId": 7,
            "eventType": "MEETING_ANALYSIS_REQUESTED",
            "aggregateId": request_id,
            "payload": {
                "requestId": request_id,
                "noteId": "0000000000009",
                "requestedAt": "2026-09-29T10:00:00Z",
            },
        }
    )


class Handler:
    """메시지마다 시험이 끝을 정합니다. `results[requestId]` 가 돌려줄 값이나 던질 예외입니다."""

    def __init__(self, **results: bool | Exception) -> None:
        self.results = results
        self.entered: list[str] = []
        self.locks: list[SingleFlight] = []
        self.gates: dict[str, anyio.Event] = {}
        self.arrived = anyio.Event()

    def gate(self, request_id: str) -> anyio.Event:
        return self.gates.setdefault(request_id, anyio.Event())

    async def __call__(self, payload: Mapping[str, Any], running: SingleFlight) -> bool:
        request_id = payload["requestId"]
        self.entered.append(request_id)
        self.locks.append(running)
        self.arrived.set()
        await self.gate(request_id).wait()
        result = self.results.get(request_id, True)
        if isinstance(result, Exception):
            raise result
        return result


class Clock:
    """주입한 sleep 입니다. 시험이 `advance()` 할 때마다 한 번 깨어납니다 — 진짜로 기다립니다."""

    def __init__(self) -> None:
        self.slept: list[float] = []
        self._ticks: asyncio.Queue[None] = asyncio.Queue()

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        await self._ticks.get()

    def advance(self) -> None:
        self._ticks.put_nowait(None)


@asynccontextmanager
async def running(
    client: FakeSqs, handler: Handler, slots: LimitedSingleFlight, clock: Clock | None = None
) -> AsyncGenerator[None]:
    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-meeting-analysis",
        handler,
        slots,
        sleep=(clock or Clock()).sleep,
    )
    task = asyncio.create_task(consumer.run())
    try:
        yield
    finally:
        task.cancel()
        client.wake()
        with pytest.raises(asyncio.CancelledError):
            await task


async def _until(condition: Any) -> None:
    """가짜 SQS 가 스레드에서 돌아 깨워 줄 이벤트가 없습니다. 조건만 보고 시간으로 판정하지 않습니다."""
    with anyio.fail_after(5):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def test_자리를_먼저_잡고_한_개씩_long_poll_로_받습니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    slots = LimitedSingleFlight(Lock(), 2)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)
        handler.gate("a").set()
        await _until(lambda: client.deleted)

    assert client.receives[0] == {
        "QueueUrl": URL,
        "MaxNumberOfMessages": 1,
        "WaitTimeSeconds": 20,
    }
    assert client.deleted == ["r0"]


async def test_자리가_없으면_받지_않고_큐에서_기다리게_둡니다() -> None:
    client = FakeSqs(_body("a"), _body("b"), _body("c"))
    handler = Handler()
    slots = LimitedSingleFlight(Lock(), 2)

    async with running(client, handler, slots):
        await _until(lambda: len(handler.entered) == 2)
        await anyio.wait_all_tasks_blocked()
        assert len(client.receives) == 2, "세 번째는 자리가 날 때까지 받지 않습니다"
        async with slots.claim("project") as acquired:
            assert not acquired, "소비자가 쥔 자리는 프로젝트 분석과 같은 수입니다"
        handler.gate("a").set()
        await _until(lambda: len(handler.entered) == 3)
        handler.gate("b").set()
        handler.gate("c").set()
        await _until(lambda: len(client.deleted) == 3)


async def test_빈_long_poll_은_자리를_돌려줍니다() -> None:
    client = FakeSqs()
    slots = LimitedSingleFlight(Lock(), 1)

    async with running(client, Handler(), slots):
        await _until(lambda: client.receives)
        client.wake()
        await _until(lambda: len(client.receives) == 2)
        async with slots.claim("project") as acquired:
            assert not acquired, "다음 long poll 이 다시 자리를 쥐고 기다립니다"
        client.wake()
        await _until(lambda: len(client.receives) == 3)


@pytest.mark.parametrize(
    ("result", "deleted"),
    [(True, ["r0"]), (False, []), (RuntimeError("callback down"), [])],
    ids=["결과를_보냈다", "잠금에_막혔다", "실패했다"],
)
async def test_처리기가_참일_때만_지웁니다(result: bool | Exception, deleted: list[str]) -> None:
    client = FakeSqs(_body("a"))
    handler = Handler(a=result)
    handler.gate("a").set()
    slots = LimitedSingleFlight(Lock(), 1)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)
        await _until(lambda: len(client.receives) == 2)

    assert client.deleted == deleted


async def test_처리기는_자리를_다시_세지_않는_잠금을_받습니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    slots = LimitedSingleFlight(Lock(), 1)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)
        async with handler.locks[0].claim("meeting-analysis:1") as acquired:
            assert acquired, "자리 1개를 소비자가 쥔 채로도 잠금은 잡힙니다"
        handler.gate("a").set()
        await _until(lambda: client.deleted)


async def test_처리하는_동안_30초마다_가시성을_120초로_늘립니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    clock = Clock()
    slots = LimitedSingleFlight(Lock(), 1)

    async with running(client, handler, slots, clock):
        await _until(lambda: handler.entered and clock.slept)
        assert client.extended == []
        clock.advance()
        await _until(lambda: len(client.extended) == 1)
        clock.advance()
        await _until(lambda: len(client.extended) == 2)
        handler.gate("a").set()
        await _until(lambda: client.deleted)

    assert clock.slept[:2] == [30, 30]
    assert client.extended == [("r0", 120), ("r0", 120)]


async def test_가시성_연장이_실패해도_처리는_이어갑니다() -> None:
    client = FakeSqs(_body("a"))
    client.extend_error = ConnectionError("sqs down")
    handler = Handler()
    clock = Clock()
    slots = LimitedSingleFlight(Lock(), 1)

    async with running(client, handler, slots, clock):
        await _until(lambda: handler.entered and clock.slept)
        clock.advance()
        await _until(lambda: len(clock.slept) == 2)
        handler.gate("a").set()
        await _until(lambda: client.deleted)


async def test_도중에_꺼지면_지우지_않아_메시지가_다시_나타납니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    slots = LimitedSingleFlight(Lock(), 1)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)

    assert client.deleted == []
    assert client.extended == [("r0", 0)], "꺼질 때 곧바로 다른 태스크가 받게 가시성을 0 으로"
    async with slots.claim("next") as acquired:
        assert acquired, "꺼질 때 자리를 돌려줍니다"


async def test_꺼질_때_가시성을_못_돌려도_종료는_막히지_않습니다(caplog: Any) -> None:
    client = FakeSqs(_body("a"))
    client.extend_error = ConnectionError("sqs down")
    handler = Handler()
    slots = LimitedSingleFlight(Lock(), 1)

    with caplog.at_level(logging.WARNING):
        async with running(client, handler, slots):
            await _until(lambda: handler.entered)

    assert client.deleted == [] and client.extended == []
    assert "ConnectionError" in caplog.text
