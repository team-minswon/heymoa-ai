"""회의 분석 큐 소비자 — 자리를 먼저 잡고 받는다 (APP-751).

가짜 SQS 는 boto3 처럼 **동기**이고, 빈 큐의 long poll 은 **정말 기다립니다.** 시험이
`wake()` 로 「20초가 지났다」를 알려야 빈 응답이 돌아옵니다. 즉시 빈 응답을 주면 루프가
바쁘게 돌아 시험이 끝나지 않습니다(한 번 그렇게 스위트를 죽였습니다).

끝낼 때 기다리는 long poll 을 깨우지 않습니다. 깨우면 버려진 스레드가 종료를 붙잡는 것이 가려집니다.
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
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, Sum

from heymoa.application.services.limited_single_flight import LimitedSingleFlight
from heymoa.infrastructure.container.analysis_lanes import build_analysis_running
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

URL = "https://sqs.local/000/heymoa-meeting-analysis"
EVENT = "MEETING_ANALYSIS_REQUESTED"
LABEL = "회의 분석"


class FakeSqs:
    """받을 때마다 `ApproximateReceiveCount` 를 올리고, 가시성을 0 으로 돌리면 큐 앞에 다시 둡니다."""

    def __init__(self, *bodies: str, queue: str = "heymoa-meeting-analysis") -> None:
        self.url = f"https://sqs.local/000/{queue}"
        self.messages: list[dict[str, Any]] = []
        self.receives: list[dict[str, Any]] = []
        self.daemon: list[bool] = []
        self.deleted: list[str] = []
        self.extended: list[tuple[str, int]] = []
        self.returned_daemon: list[bool] = []
        self.extend_daemon: list[bool] = []
        self.extend_error: Exception | None = None
        self._hidden: dict[str, dict[str, Any]] = {}
        self._condition = threading.Condition()
        self._woken = False
        for body in bodies:
            self.arrive(body)

    def get_queue_url(self, *, QueueName: str) -> dict[str, str]:  # noqa: N803
        return {"QueueUrl": f"https://sqs.local/000/{QueueName}"}

    def arrive(self, body: str, received: int = 0) -> None:
        """메시지가 큐에 들어옵니다. 기다리던 long poll 이 있으면 받습니다."""
        with self._condition:
            index = len(self.messages) + len(self._hidden) + len(self.deleted)
            self.messages.append(
                {
                    "MessageId": f"m{index}",
                    "ReceiptHandle": f"r{index}",
                    "Body": body,
                    "received": received,
                }
            )
            self._condition.notify_all()

    def receive_message(self, **kwargs: Any) -> dict[str, Any]:
        with self._condition:
            self.receives.append(kwargs)
            self.daemon.append(threading.current_thread().daemon)
            if not self.messages:
                # 메시지가 오거나 시험이 시간을 흘려보낼 때까지 기다립니다.
                self._condition.wait_for(lambda: self.messages or self._woken)
                self._woken = False
            taken = self.messages[: kwargs["MaxNumberOfMessages"]]
            self.messages = self.messages[len(taken) :]
            for message in taken:
                message["received"] += 1
                self._hidden[message["ReceiptHandle"]] = message
            return {"Messages": [_delivered(message) for message in taken]} if taken else {}

    def wake(self) -> None:
        with self._condition:
            self._woken = True
            self._condition.notify_all()

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        assert QueueUrl == self.url
        self.deleted.append(ReceiptHandle)
        self._hidden.pop(ReceiptHandle, None)

    def change_message_visibility(
        self,
        *,
        QueueUrl: str,  # noqa: N803
        ReceiptHandle: str,  # noqa: N803
        VisibilityTimeout: int,  # noqa: N803
    ) -> None:
        assert QueueUrl == self.url
        if self.extend_error is not None:
            raise self.extend_error
        self.extended.append((ReceiptHandle, VisibilityTimeout))
        if VisibilityTimeout != 0:
            self.extend_daemon.append(threading.current_thread().daemon)
        if VisibilityTimeout == 0:
            self.returned_daemon.append(threading.current_thread().daemon)
            with self._condition:
                self.messages.insert(0, self._hidden.pop(ReceiptHandle))
                self._condition.notify_all()


def _delivered(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "MessageId": message["MessageId"],
        "ReceiptHandle": message["ReceiptHandle"],
        "Body": message["Body"],
        "Attributes": {"ApproximateReceiveCount": str(message["received"])},
    }


def _body(request_id: str, event: str = EVENT) -> str:
    return json.dumps(
        {
            "eventId": 7,
            "eventType": event,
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
        self.gates: dict[str, anyio.Event] = {}
        self.arrived = anyio.Event()

    def gate(self, request_id: str) -> anyio.Event:
        return self.gates.setdefault(request_id, anyio.Event())

    async def __call__(self, payload: Mapping[str, Any]) -> bool:
        request_id = payload["requestId"]
        self.entered.append(request_id)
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
    client: FakeSqs,
    handler: Handler,
    slots: LimitedSingleFlight,
    clock: Clock | None = None,
    observer: QueueConsumerObserver | None = None,
) -> AsyncGenerator[None]:
    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-meeting-analysis",
        handler,
        slots,
        sleep=(clock or Clock()).sleep,
        event_type=EVENT,
        label=LABEL,
        observer=observer or QueueConsumerObserver(),
    )
    task = asyncio.create_task(consumer.run())
    try:
        yield
    finally:
        task.cancel()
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
    slots = LimitedSingleFlight(2)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)
        handler.gate("a").set()
        await _until(lambda: client.deleted)

    assert client.receives[0] == {
        "QueueUrl": URL,
        "MaxNumberOfMessages": 1,
        "WaitTimeSeconds": 20,
        "AttributeNames": ["ApproximateReceiveCount"],
    }
    assert client.deleted == ["r0"]


async def test_자리가_없으면_받지_않고_큐에서_기다리게_둡니다() -> None:
    """풀을 소비자 하나가 쓰니 자리 전부를 씁니다. 자리 둘이면 둘까지 받고 셋째는 큐에 둡니다."""
    client = FakeSqs(_body("a"), _body("b"), _body("c"))
    handler = Handler()
    slots = LimitedSingleFlight(2)

    async with running(client, handler, slots):
        await _until(lambda: len(handler.entered) == 2)
        await anyio.wait_all_tasks_blocked()
        assert len(client.receives) == 2, "세 번째는 자리가 날 때까지 받지 않습니다"
        handler.gate("a").set()
        await _until(lambda: len(handler.entered) == 3)
        handler.gate("b").set()
        handler.gate("c").set()
        await _until(lambda: len(client.deleted) == 3)


async def test_자리가_하나여도_그_자리로_받아_처리합니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler()
    slots = LimitedSingleFlight(1)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered == ["a"])
        handler.gate("a").set()
        await _until(lambda: handler.entered == ["a", "b"])
        handler.gate("b").set()
        await _until(lambda: len(client.deleted) == 2)


async def test_다른_이벤트와_라벨로_세운_소비자는_자기_이벤트만_처리하고_라벨을_로그에_씁니다(
    caplog: Any,
) -> None:
    project_url = "https://sqs.local/000/heymoa-project-analysis"
    client = FakeSqs(
        _body("p", "PROJECT_ANALYSIS_REQUESTED"),
        _body("m", "MEETING_ANALYSIS_REQUESTED"),
        queue="heymoa-project-analysis",
    )
    client.arrive(_body("old", "PROJECT_ANALYSIS_REQUESTED"), received=9)
    handler = Handler(old=False)
    handler.gate("p").set()
    handler.gate("old").set()
    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-project-analysis",
        handler,
        LimitedSingleFlight(2),
        event_type="PROJECT_ANALYSIS_REQUESTED",
        label="프로젝트 분석",
        observer=QueueConsumerObserver(),
    )

    with caplog.at_level(logging.INFO):
        task = asyncio.create_task(consumer.run())
        try:
            await _until(lambda: len(client.deleted) == 2 and "old" in handler.entered)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    assert client.receives[0]["QueueUrl"] == project_url
    assert handler.entered[:1] == ["p"] and "m" not in handler.entered
    assert set(client.deleted) == {"r0", "r1"}, "처리기가 없는 이벤트는 모르는 것이라 지웁니다"
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == [
        "프로젝트 분석 요청이 여러 번 되돌아와 곧 DLQ 로 갈 수 있습니다: request_id=old receive_count=10"
    ]


async def test_회의가_몰려_회의_자리가_다_차도_프로젝트_소비자는_자기_자리로_받습니다() -> None:
    """풀이 둘이라 회의 큐가 밀려도 프로젝트 분석의 자리는 비지 않습니다."""
    database = load_policies().database.model_copy(update={"analysis_share": 4})
    slots = build_analysis_running(database)
    meeting_client = FakeSqs(_body("m1"), _body("m2"))
    meeting = Handler()
    project_client = FakeSqs(
        _body("p", "PROJECT_ANALYSIS_REQUESTED"), queue="heymoa-project-analysis"
    )
    project = Handler()
    project.gate("p").set()
    project_consumer = AnalysisQueueConsumer(
        project_client,
        "heymoa-project-analysis",
        project,
        slots.project,
        event_type="PROJECT_ANALYSIS_REQUESTED",
        label="프로젝트 분석",
        observer=QueueConsumerObserver(),
    )

    async with running(meeting_client, meeting, slots.meeting):
        await _until(lambda: meeting.entered == ["m1"])
        await anyio.wait_all_tasks_blocked()
        assert len(meeting_client.receives) == 1, "회의 자리가 다 차서 m2 는 큐에 둡니다"
        task = asyncio.create_task(project_consumer.run())
        try:
            await _until(lambda: project_client.deleted == ["r0"])
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    assert project.entered == ["p"]
    assert meeting.entered == ["m1"]


async def test_빈_long_poll_은_공유_자리를_쥐지_않습니다() -> None:
    client = FakeSqs()
    slots = LimitedSingleFlight(1)

    async with running(client, Handler(), slots):
        await _until(lambda: client.receives)
        async with slots.claim("project") as acquired:
            assert acquired, "기다리는 long poll 이 프로젝트 분석 자리를 막지 않습니다"


async def test_받은_뒤_자리가_없으면_곧바로_되돌리고_자리가_날_때까지_받지_않습니다() -> None:
    client = FakeSqs()
    handler = Handler()
    handler.gate("a").set()
    slots = LimitedSingleFlight(2)

    projects_done = anyio.Event()
    held: list[bool] = []

    async def project(key: str) -> None:
        async with slots.claim(key) as acquired:
            held.append(acquired)
            await projects_done.wait()

    async with running(client, handler, slots), anyio.create_task_group() as projects:
        await _until(lambda: client.receives)
        projects.start_soon(project, "p1")
        projects.start_soon(project, "p2")
        await _until(lambda: len(held) == 2)
        assert held == [True, True]
        client.arrive(_body("a"))
        await _until(lambda: client.extended)
        await anyio.wait_all_tasks_blocked()
        assert client.extended == [("r0", 0)], "보이지 않게 쥔 채 자리를 기다리지 않습니다"
        assert handler.entered == []
        assert len(client.receives) == 1, "자리가 날 때까지 다시 받지 않습니다"
        projects_done.set()
        await _until(lambda: client.deleted)

    assert handler.entered == ["a"]
    assert client.deleted == ["r0"]


async def test_받기_횟수가_10_이상이면_요청마다_ERROR_를_한_번_남깁니다(caplog: Any) -> None:
    client = FakeSqs()
    client.arrive(_body("young"), received=8)
    client.arrive(_body("old"), received=9)
    handler = Handler(young=False, old=False)
    handler.gate("young").set()
    handler.gate("old").set()
    slots = LimitedSingleFlight(2)

    with caplog.at_level(logging.INFO):
        async with running(client, handler, slots):
            await _until(lambda: len(handler.entered) == 2)
            client.change_message_visibility(QueueUrl=URL, ReceiptHandle="r1", VisibilityTimeout=0)
            await _until(lambda: len(handler.entered) == 3)

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert [r.getMessage() for r in errors] == [
        "회의 분석 요청이 여러 번 되돌아와 곧 DLQ 로 갈 수 있습니다: request_id=old receive_count=10"
    ]
    assert "noteId" not in caplog.text and "0000000000009" not in caplog.text


@pytest.mark.parametrize("how", ["stop", "cancel"])
async def test_멈추면_받던_long_poll_을_버리고_늦게_온_메시지는_곧바로_되돌립니다(how: str) -> None:
    client = FakeSqs()
    handler = Handler()
    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-meeting-analysis",
        handler,
        LimitedSingleFlight(2),
        event_type=EVENT,
        label=LABEL,
        observer=QueueConsumerObserver(),
    )
    task = asyncio.create_task(consumer.run())
    await _until(lambda: client.receives)

    with anyio.fail_after(5):
        if how == "stop":
            consumer.stop()
            await task
        else:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert client.daemon == [True], "버린 long poll 이 프로세스 종료를 붙잡지 않습니다"

    client.arrive(_body("a"))
    await _until(lambda: client.extended)
    assert client.extended == [("r0", 0)], "120초 숨기지 않고 곧바로 다른 태스크에 넘깁니다"
    assert handler.entered == [] and len(client.receives) == 1


async def test_멈춰도_처리_중인_분석은_끝내고_지웁니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-meeting-analysis",
        handler,
        LimitedSingleFlight(3),
        event_type=EVENT,
        label=LABEL,
        observer=QueueConsumerObserver(),
    )
    task = asyncio.create_task(consumer.run())
    await _until(lambda: handler.entered and len(client.receives) == 2)

    consumer.stop()
    handler.gate("a").set()
    with anyio.fail_after(5):
        await task

    assert client.deleted == ["r0"]
    assert len(client.receives) == 2


@pytest.mark.parametrize(
    ("result", "deleted"),
    [(True, ["r0"]), (False, []), (RuntimeError("callback down"), [])],
    ids=["결과를_보냈다", "잠금에_막혔다", "실패했다"],
)
async def test_처리기가_참일_때만_지웁니다(result: bool | Exception, deleted: list[str]) -> None:
    client = FakeSqs(_body("a"))
    handler = Handler(a=result)
    handler.gate("a").set()
    slots = LimitedSingleFlight(1)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)
        await _until(lambda: len(client.receives) == 2)

    assert client.deleted == deleted


async def test_처리하는_동안_30초마다_가시성을_120초로_늘립니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    clock = Clock()
    slots = LimitedSingleFlight(1)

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
    assert client.extend_daemon == [True, True], "멈춘 연장 호출이 프로세스 종료를 붙잡지 않습니다"


async def test_가시성_연장이_실패해도_처리는_이어갑니다() -> None:
    client = FakeSqs(_body("a"))
    client.extend_error = ConnectionError("sqs down")
    handler = Handler()
    clock = Clock()
    slots = LimitedSingleFlight(1)

    async with running(client, handler, slots, clock):
        await _until(lambda: handler.entered and clock.slept)
        clock.advance()
        await _until(lambda: len(clock.slept) == 2)
        handler.gate("a").set()
        await _until(lambda: client.deleted)


async def test_도중에_꺼지면_지우지_않아_메시지가_다시_나타납니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    slots = LimitedSingleFlight(1)

    async with running(client, handler, slots):
        await _until(lambda: handler.entered)

    assert client.deleted == []
    assert client.extended == [("r0", 0)], "꺼질 때 곧바로 다른 태스크가 받게 가시성을 0 으로"
    assert client.returned_daemon == [True], (
        "3초 상한을 넘긴 되돌림이 프로세스 종료를 붙잡지 않습니다"
    )
    async with slots.claim("next") as acquired:
        assert acquired, "꺼질 때 자리를 돌려줍니다"


async def test_꺼질_때_가시성을_못_돌려도_종료는_막히지_않습니다(caplog: Any) -> None:
    client = FakeSqs(_body("a"))
    client.extend_error = ConnectionError("sqs down")
    handler = Handler()
    slots = LimitedSingleFlight(1)

    with caplog.at_level(logging.WARNING):
        async with running(client, handler, slots):
            await _until(lambda: handler.entered)

    assert client.deleted == [] and client.extended == []
    assert "ConnectionError" in caplog.text


async def test_멈춘_뒤_상한을_넘긴_분석은_취소하고_곧바로_되돌립니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    slept: list[float] = []
    drained = asyncio.Event()

    async def sleep(seconds: float) -> None:
        """상한만 시험이 흘려보냅니다. 가시성 연장은 이 시험 동안 깨지 않습니다."""
        slept.append(seconds)
        await (drained if seconds == 90 else asyncio.Event()).wait()

    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-meeting-analysis",
        handler,
        LimitedSingleFlight(3),
        sleep=sleep,
        drain_seconds=90,
        event_type=EVENT,
        label=LABEL,
        observer=QueueConsumerObserver(),
    )
    task = asyncio.create_task(consumer.run())
    await _until(lambda: handler.entered and len(client.receives) == 2)

    consumer.stop()
    await _until(lambda: 90 in slept)
    await asyncio.sleep(0)
    assert not task.done(), "상한 전에는 도는 분석을 기다립니다"
    drained.set()
    done, _ = await asyncio.wait({task}, timeout=5)

    assert done == {task} and not task.cancelled(), (
        "상한이 스스로 끝냅니다 — 밖에서 취소하지 않습니다"
    )
    assert client.deleted == []
    # 되돌린 메시지를 버려진 long poll 이 한 번 더 받았다가 되돌리기도 합니다. 둘 다 가시성 0 입니다.
    assert set(client.extended) == {("r0", 0)}, "지우지 않고 다른 태스크가 곧바로 받게 합니다"


async def test_결과를_보낸_뒤_상한_취소가_와도_되돌리지_않고_지웁니다() -> None:
    """되돌리면 결과를 이미 보낸 요청이 다시 와 LLM 을 한 번 더 돕니다.

    처리기가 참을 돌려준 뒤 가시성 연장이 아직 끝나지 않은 사이에 상한 취소가 오는 자리입니다.
    """
    client = FakeSqs(_body("a"))
    drained = asyncio.Event()
    extension = asyncio.Event()
    returned = asyncio.Event()

    async def sleep(seconds: float) -> None:
        if seconds == 90:
            await drained.wait()
            return
        with anyio.CancelScope(shield=True):
            await extension.wait()

    async def delivered(payload: Mapping[str, Any]) -> bool:
        returned.set()
        return True

    consumer = AnalysisQueueConsumer(
        client,
        "heymoa-meeting-analysis",
        delivered,
        LimitedSingleFlight(3),
        sleep=sleep,
        drain_seconds=90,
        event_type=EVENT,
        label=LABEL,
        observer=QueueConsumerObserver(),
    )
    task = asyncio.create_task(consumer.run())
    await _until(returned.is_set)
    await anyio.wait_all_tasks_blocked()
    assert client.deleted == [], "가시성 연장이 끝나기를 기다리는 중입니다"

    consumer.stop()
    drained.set()
    await anyio.wait_all_tasks_blocked()
    extension.set()
    done, _ = await asyncio.wait({task}, timeout=5)

    assert done == {task}
    assert client.deleted == ["r0"]
    assert ("r0", 0) not in client.extended


class Metrics:
    """메모리에 쌓은 지표입니다. 합계는 레이블 묶음별로, 히스토그램은 건수만 봅니다."""

    def __init__(self) -> None:
        self.reader = InMemoryMetricReader()
        self.provider = MeterProvider(metric_readers=[self.reader])
        self.observer = QueueConsumerObserver(self.provider.get_meter("test"))

    def sums(self, name: str) -> dict[tuple[tuple[str, Any], ...], int]:
        return {
            tuple(sorted((point.attributes or {}).items())): int(point.value)
            for metric in self._metrics(name)
            if isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }

    def histogram_count(self, name: str) -> int:
        return sum(
            point.count
            for metric in self._metrics(name)
            if isinstance(metric.data, Histogram)
            for point in metric.data.data_points
        )

    def _metrics(self, name: str) -> list[Any]:
        data = self.reader.get_metrics_data()
        return [
            metric
            for resource in (data.resource_metrics if data else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == name
        ]


def _outcome(outcome: str, reason: str) -> tuple[tuple[str, Any], ...]:
    return (("outcome", outcome), ("queue", "heymoa-meeting-analysis"), ("reason", reason))


async def test_지운_메시지와_남긴_메시지를_사유와_함께_셉니다() -> None:
    """ERROR 로그 없이 남는 메시지(다른 쪽이 도는 중·처리 실패)가 지표에만 보입니다."""
    client = FakeSqs(_body("a"), _body("b"), _body("c"))
    handler = Handler(b=False, c=RuntimeError("callback 실패"))
    metrics = Metrics()
    for request_id in "abc":
        handler.gate(request_id).set()

    async with running(client, handler, LimitedSingleFlight(4), observer=metrics.observer):
        await _until(lambda: sum(metrics.sums("heymoa.queue.message").values()) == 3)

    assert metrics.sums("heymoa.queue.message") == {
        _outcome("deleted", "handled"): 1,
        _outcome("kept", "busy"): 1,
        _outcome("kept", "failed"): 1,
    }


async def test_지우지_못한_메시지는_따로_셉니다() -> None:
    class Undeletable(FakeSqs):
        def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
            raise OSError("sqs down")

    client = Undeletable(_body("a"))
    handler = Handler()
    handler.gate("a").set()
    metrics = Metrics()

    async with running(client, handler, LimitedSingleFlight(2), observer=metrics.observer):
        await _until(lambda: metrics.sums("heymoa.queue.message"))

    assert metrics.sums("heymoa.queue.message") == {_outcome("delete_failed", "handled"): 1}


async def test_받기_실패를_셉니다() -> None:
    class Unreachable(FakeSqs):
        def get_queue_url(self, *, QueueName: str) -> dict[str, str]:  # noqa: N803
            raise OSError("sqs down")

    metrics = Metrics()
    clock = Clock()

    async with running(Unreachable(), Handler(), LimitedSingleFlight(2), clock, metrics.observer):
        await _until(lambda: clock.slept)

    assert metrics.sums("heymoa.queue.receive_failure") == {
        (("error_type", "OSError"), ("queue", "heymoa-meeting-analysis")): 1
    }


async def test_처리_실패를_오류_유형과_함께_셉니다() -> None:
    """남긴 이유가 `failed` 하나로 뭉치면 무엇이 DLQ 로 가고 있는지 지표로 못 가립니다."""
    client = FakeSqs(_body("a"))
    handler = Handler(a=RuntimeError("callback 실패"))
    handler.gate("a").set()
    metrics = Metrics()

    async with running(client, handler, LimitedSingleFlight(2), observer=metrics.observer):
        await _until(lambda: metrics.sums("heymoa.queue.handler_failure"))

    assert metrics.sums("heymoa.queue.handler_failure") == {
        (("error_type", "RuntimeError"), ("queue", "heymoa-meeting-analysis")): 1
    }


async def test_지우기가_시간을_넘기면_지우지_못한_것으로_셉니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()

    class Slow(FakeSqs):
        def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
            release.wait()

    monkeypatch.setattr("heymoa.infrastructure.workers.queue_consumer.RETURN_TIMEOUT_SECONDS", 0.05)
    handler = Handler()
    handler.gate("a").set()
    metrics = Metrics()

    try:
        async with running(
            Slow(_body("a")), handler, LimitedSingleFlight(2), observer=metrics.observer
        ):
            await _until(lambda: metrics.sums("heymoa.queue.message"))
        counted = metrics.sums("heymoa.queue.message")
    finally:
        release.set()

    assert counted == {_outcome("delete_failed", "handled"): 1}


async def test_시간을_넘긴_되돌리기가_늦게_끝나도_한_번만_셉니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    finished = threading.Event()

    class Late(FakeSqs):
        def change_message_visibility(self, **kwargs: Any) -> None:
            if kwargs["VisibilityTimeout"] == 0:
                release.wait()
                finished.set()

    monkeypatch.setattr("heymoa.infrastructure.workers.queue_consumer.RETURN_TIMEOUT_SECONDS", 0.05)
    handler = Handler()
    metrics = Metrics()

    try:
        async with running(
            Late(_body("a")), handler, LimitedSingleFlight(1), observer=metrics.observer
        ):
            await _until(lambda: handler.entered)
        await _until(lambda: metrics.sums("heymoa.queue.message"))
    finally:
        release.set()
    await _until(finished.is_set)

    assert metrics.sums("heymoa.queue.message") == {_outcome("return_failed", "shutdown"): 1}
