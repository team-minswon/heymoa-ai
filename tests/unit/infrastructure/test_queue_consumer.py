"""SQS 소비 바닥 — 가짜 클라이언트로.

가짜는 boto3 처럼 **동기**이고, 빈 큐의 long poll 은 `WaitTimeSeconds` 만큼 **정말 기다립니다.**
즉시 빈 응답을 주면 루프가 바쁘게 돌아 시험이 끝나지 않거나, 운영에 없는 모양을 통과시킵니다.
"""

import asyncio
import json
import logging
import re
import threading
from collections.abc import Mapping
from typing import Any

import pytest

from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.workers.queue_consumer import SqsConsumer

URL = "https://sqs.local/000/heymoa-ai"


class FakeSqs:
    def __init__(self, *bodies: str, receive_errors: int = 0) -> None:
        self.messages = [
            {"MessageId": f"m{index}", "ReceiptHandle": f"r{index}", "Body": body}
            for index, body in enumerate(bodies)
        ]
        self.deleted: list[str] = []
        self.receives: list[dict[str, Any]] = []
        self.receive_errors = receive_errors
        self.closed = threading.Event()
        """시험이 끝날 때 세웁니다. 기다리던 long poll 이 바로 돌아옵니다."""

    def get_queue_url(self, *, QueueName: str) -> dict[str, str]:  # noqa: N803
        return {"QueueUrl": f"https://sqs.local/000/{QueueName}"}

    def receive_message(self, **kwargs: Any) -> dict[str, Any]:
        self.receives.append(kwargs)
        if self.receive_errors:
            self.receive_errors -= 1
            raise ConnectionError("sqs down")
        if not self.messages:
            self.closed.wait(kwargs["WaitTimeSeconds"])
            return {}
        taken = self.messages[: kwargs["MaxNumberOfMessages"]]
        self.messages = self.messages[len(taken) :]
        return {"Messages": taken}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        assert QueueUrl == URL
        self.deleted.append(ReceiptHandle)


def _body(event_type: str, payload: Mapping[str, Any] | None = None) -> str:
    return json.dumps(
        {"eventId": 7, "eventType": event_type, "aggregateId": "n", "payload": payload or {}}
    )


class Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.payloads: list[Mapping[str, Any]] = []
        self.error = error

    async def __call__(self, payload: Mapping[str, Any]) -> None:
        self.payloads.append(payload)
        if self.error is not None:
            raise self.error


def _consumer(client: FakeSqs, **handlers: Recorder) -> SqsConsumer:
    return SqsConsumer(client, "heymoa-ai", handlers, observer=QueueConsumerObserver())


async def test_처리에_성공한_메시지만_지웁니다() -> None:
    client = FakeSqs(_body("NOTE_DELETED", {"noteId": "a"}))
    handler = Recorder()

    await _consumer(client, NOTE_DELETED=handler).poll(URL)

    assert handler.payloads == [{"noteId": "a"}]
    assert client.deleted == ["r0"]


async def test_long_poll_20초로_한_개씩_받습니다() -> None:
    """여럿을 받아 차례로 처리하면 가시성을 늘리지 않는 뒤 메시지가 처리 중에 다시 보여 두 번 돕니다."""
    client = FakeSqs(*[_body("NOTE_DELETED")] * 3)

    await _consumer(client, NOTE_DELETED=Recorder()).poll(URL)

    assert client.receives[0] == {
        "QueueUrl": URL,
        "MaxNumberOfMessages": 1,
        "WaitTimeSeconds": 20,
        "AttributeNames": ["ApproximateReceiveCount"],
    }
    assert len(client.deleted) == 1


async def test_처리가_실패하면_지우지_않아_재배달됩니다(caplog: Any) -> None:
    client = FakeSqs(_body("NOTE_DELETED"), _body("NOTE_DELETED"))
    handler = Recorder(RuntimeError("db down"))

    consumer = _consumer(client, NOTE_DELETED=handler)
    with caplog.at_level(logging.WARNING):
        await consumer.poll(URL)
        await consumer.poll(URL)

    assert len(handler.payloads) == 2, "한 메시지의 실패가 뒤 메시지를 막지 않습니다"
    assert client.deleted == []
    assert "RuntimeError" in caplog.text


async def test_처리_실패는_난_자리를_남기고_메시지는_싣지_않습니다(caplog: Any) -> None:
    client = FakeSqs(_body("NOTE_DELETED"))

    with caplog.at_level(logging.WARNING):
        await _consumer(client, NOTE_DELETED=Recorder(RuntimeError("회의 본문"))).poll(URL)

    assert re.search(r"error_type=RuntimeError where=queue_consumer\._handle:\d+", caplog.text)


async def test_모르는_eventType은_WARN_후_지웁니다(caplog: Any) -> None:
    client = FakeSqs(_body("SOMETHING_NEW"))

    with caplog.at_level(logging.WARNING):
        await _consumer(client, NOTE_DELETED=Recorder()).poll(URL)

    assert client.deleted == ["r0"]
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert "SOMETHING_NEW" in caplog.text


async def test_봉투를_못_읽으면_지우지_않습니다() -> None:
    """삼키면 조용히 사라집니다. 남겨 두면 DLQ 에서 볼 수 있습니다."""
    client = FakeSqs("not-json")

    await _consumer(client, NOTE_DELETED=Recorder()).poll(URL)

    assert client.deleted == []


async def test_루프는_빈_큐에서_long_poll_로_기다리고_취소로_끝납니다() -> None:
    client = FakeSqs(_body("NOTE_DELETED"))
    handled = asyncio.Event()

    async def handler(_: Mapping[str, Any]) -> None:
        handled.set()

    task = asyncio.create_task(
        SqsConsumer(
            client, "heymoa-ai", {"NOTE_DELETED": handler}, observer=QueueConsumerObserver()
        ).run()
    )
    try:
        await asyncio.wait_for(handled.wait(), 5)
        await asyncio.sleep(0.1)
        assert (client.deleted, len(client.receives)) == (["r0"], 2), (
            "빈 큐를 바쁘게 다시 묻지 않습니다"
        )
    finally:
        task.cancel()
        client.closed.set()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_수신이_실패하면_쉬었다가_다시_묻습니다(caplog: Any) -> None:
    client = FakeSqs(receive_errors=3)
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise asyncio.CancelledError

    consumer = SqsConsumer(
        client, "heymoa-ai", {}, retry_seconds=5.0, sleep=sleep, observer=QueueConsumerObserver()
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(asyncio.CancelledError):
        await consumer.run()

    assert sleeps == [5.0, 5.0, 5.0]
    assert len(client.receives) == 3
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1, "같은 실패는 접어 찍습니다"


async def test_받기가_5분_넘게_이어서_실패하면_ERROR_를_한_번_남기고_회복은_INFO_로_남깁니다(
    caplog: Any,
) -> None:
    client = FakeSqs(_body("NOTE_DELETED"), receive_errors=70)
    now = [0.0]

    async def sleep(seconds: float) -> None:
        now[0] += seconds

    async def recovered(_: Mapping[str, Any]) -> None:
        consumer.stop_intake()

    consumer = SqsConsumer(
        client,
        "heymoa-ai",
        {"NOTE_DELETED": recovered},
        retry_seconds=5.0,
        sleep=sleep,
        monotonic=lambda: now[0],
        observer=QueueConsumerObserver(),
    )
    with caplog.at_level(logging.DEBUG):
        await consumer.run()

    loud = [
        (r.levelno, r.getMessage().split(" where=")[0])
        for r in caplog.records
        if r.levelno >= logging.INFO
    ]
    assert loud == [
        (logging.WARNING, "큐 수신에 실패했습니다: queue=heymoa-ai error_type=ConnectionError"),
        (
            logging.ERROR,
            "큐 수신이 5분 넘게 이어서 실패합니다: queue=heymoa-ai error_type=ConnectionError "
            "failing_seconds=300",
        ),
        (
            logging.INFO,
            "큐 수신이 회복했습니다: queue=heymoa-ai error_type=ConnectionError "
            "failing_seconds=350",
        ),
    ]
    assert client.deleted == ["r0"]


async def test_5분이_안_된_실패는_ERROR_를_내지_않습니다(caplog: Any) -> None:
    client = FakeSqs(_body("NOTE_DELETED"), receive_errors=59)
    now = [0.0]

    async def sleep(seconds: float) -> None:
        now[0] += seconds

    async def recovered(_: Mapping[str, Any]) -> None:
        consumer.stop_intake()

    consumer = SqsConsumer(
        client,
        "heymoa-ai",
        {"NOTE_DELETED": recovered},
        retry_seconds=5.0,
        sleep=sleep,
        monotonic=lambda: now[0],
        observer=QueueConsumerObserver(),
    )
    with caplog.at_level(logging.DEBUG):
        await consumer.run()

    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
