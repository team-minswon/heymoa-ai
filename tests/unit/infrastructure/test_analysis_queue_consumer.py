"""분석 큐 소비자 — 고정 일꾼 `workers` 개가 하나씩 받아 처리한다 (APP-845).

가짜 SQS 는 aioboto3 처럼 **코루틴**이고, 빈 큐의 long poll 은 **정말 기다립니다.** 시험이
`wake()` 로 「20초가 지났다」를 알려야 빈 응답이 돌아옵니다. 즉시 빈 응답을 주면 일꾼이
바쁘게 돌아 시험이 끝나지 않습니다.

시간은 주입한 `Clock` 이 쥡니다. 실제로 자지 않고, 시험이 `advance(초)` 를 불러야 그 길이를
기다리던 sleep 이 깨어납니다.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import anyio
import anyio.lowlevel
import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, Sum

from heymoa.application.policies.runtime import AnalysisQueuePolicy, LeaseRenewalPolicy
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.workers.loop_lag import PROBE_SECONDS
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

URL = "https://sqs.local/000/heymoa-meeting-analysis"
PROJECT_URL = "https://sqs.local/000/heymoa-project-analysis"
EVENT = "MEETING_ANALYSIS_REQUESTED"
PROJECT_EVENT = "PROJECT_ANALYSIS_REQUESTED"
LABEL = "회의 분석"
TIMEOUT_MODULE = "heymoa.infrastructure.workers.queue_consumer.RETURN_TIMEOUT_SECONDS"
QUEUE_POLICY = AnalysisQueuePolicy(
    visibility_seconds=120,
    extend_every_seconds=30,
    connect_timeout_seconds=5,
    read_timeout_seconds=25,
    max_attempts=2,
    call_timeout_seconds=10,
    extend_failures_before_alert=3,
    lease_renewal=LeaseRenewalPolicy(ttl_seconds=75, every_seconds=15),
)
"""배포와 같은 모양입니다. 연장 호출 상한만 시험이 짧게 바꿉니다 — 실제 시계를 기다립니다."""


async def _hang() -> None:
    await asyncio.Event().wait()


class FakeSqs:
    """받을 때마다 `ApproximateReceiveCount` 를 올리고, 가시성을 0 으로 돌리면 큐 앞에 다시 둡니다."""

    def __init__(self, *bodies: str, queue: str = "heymoa-meeting-analysis") -> None:
        self.queue = queue
        self.url = f"https://sqs.local/000/{queue}"
        self.messages: list[dict[str, Any]] = []
        self.receives: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.extended: list[tuple[str, int]] = []
        self.closed = False
        self.queue_error: Exception | None = None
        self.change_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.hang_delete = False
        self.hang_return = False
        self.hang_extend = False
        self.hidden: dict[str, dict[str, Any]] = {}
        self._waiters: list[asyncio.Future[bool]] = []
        for body in bodies:
            self.arrive(body)

    @asynccontextmanager
    async def open(self) -> AsyncGenerator["FakeSqs"]:
        try:
            yield self
        finally:
            self.closed = True

    async def get_queue_url(self, *, QueueName: str) -> dict[str, str]:  # noqa: N803
        if self.queue_error is not None:
            raise self.queue_error
        return {"QueueUrl": f"https://sqs.local/000/{QueueName}"}

    def arrive(self, body: str, received: int = 0) -> None:
        """메시지가 큐에 들어옵니다. 기다리던 long poll 이 있으면 받습니다."""
        index = len(self.messages) + len(self.hidden) + len(self.deleted)
        self.messages.append(
            {
                "MessageId": f"m{index}",
                "ReceiptHandle": f"r{index}",
                "Body": body,
                "received": received,
            }
        )
        self._release(woken=False)

    def wake(self) -> None:
        """「20초가 지났다」 — 기다리던 long poll 이 빈 응답으로 돌아옵니다."""
        self._release(woken=True)

    def _release(self, *, woken: bool) -> None:
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(woken)

    async def receive_message(self, **kwargs: Any) -> dict[str, Any]:
        self.receives.append(kwargs)
        while not self.messages:
            waiter: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            self._waiters.append(waiter)
            try:
                woken = await waiter
            finally:
                self._waiters.remove(waiter)
            if woken:
                return {}
        taken = self.messages[: kwargs["MaxNumberOfMessages"]]
        self.messages = self.messages[len(taken) :]
        for message in taken:
            message["received"] += 1
            self.hidden[message["ReceiptHandle"]] = message
        return {"Messages": [_delivered(message) for message in taken]}

    async def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        assert QueueUrl == self.url
        if self.hang_delete:
            await _hang()
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(ReceiptHandle)
        self.hidden.pop(ReceiptHandle, None)

    async def change_message_visibility(
        self,
        *,
        QueueUrl: str,  # noqa: N803
        ReceiptHandle: str,  # noqa: N803
        VisibilityTimeout: int,  # noqa: N803
    ) -> None:
        assert QueueUrl == self.url
        if VisibilityTimeout == 0 and self.hang_return:
            await _hang()
        if VisibilityTimeout > 0 and self.hang_extend:
            await _hang()
        if self.change_error is not None:
            raise self.change_error
        self.extended.append((ReceiptHandle, VisibilityTimeout))
        if VisibilityTimeout == 0:
            self.messages.insert(0, self.hidden.pop(ReceiptHandle))
            self._release(woken=False)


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

    def gate(self, request_id: str) -> anyio.Event:
        return self.gates.setdefault(request_id, anyio.Event())

    async def __call__(self, payload: Mapping[str, Any]) -> bool:
        request_id = payload["requestId"]
        self.entered.append(request_id)
        await self.gate(request_id).wait()
        result = self.results.get(request_id, True)
        if isinstance(result, Exception):
            raise result
        return result


class Clock:
    """주입한 sleep 과 monotonic 입니다. 시험이 `advance(초)` 하면 그 길이를 기다리던 sleep 이 깨어납니다."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []
        self._pending: list[tuple[float, asyncio.Future[None]]] = []

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        entry = (seconds, asyncio.get_running_loop().create_future())
        self._pending.append(entry)
        try:
            await entry[1]
        finally:
            self._pending.remove(entry)

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        for length, waiter in self._pending:
            if length == seconds and not waiter.done():
                waiter.set_result(None)


class Run:
    def __init__(self, consumer: AnalysisQueueConsumer) -> None:
        self.consumer = consumer
        self.task = asyncio.create_task(consumer.run())


@asynccontextmanager
async def running(
    client: FakeSqs,
    handler: Any,
    *,
    workers: int = 1,
    clock: Clock | None = None,
    observer: QueueConsumerObserver | None = None,
    event_type: str = EVENT,
    label: str = LABEL,
    drain_seconds: float = 90,
    intake: Any = None,
    queue_policy: AnalysisQueuePolicy = QUEUE_POLICY,
    additional_handlers: Mapping[str, Any] | None = None,
) -> AsyncGenerator[Run]:
    clock = clock or Clock()
    run = Run(
        AnalysisQueueConsumer(
            client.open,
            client.queue,
            handler,
            workers=workers,
            event_type=event_type,
            additional_handlers=additional_handlers,
            label=label,
            observer=observer or QueueConsumerObserver(),
            queue_policy=queue_policy,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            drain_seconds=drain_seconds,
            intake=intake,
        )
    )
    try:
        yield run
    finally:
        run.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run.task


async def _settle() -> None:
    """돌 수 있는 태스크가 다 멈출 때까지 기다립니다. 시간으로 판정하지 않습니다."""
    await anyio.wait_all_tasks_blocked()


async def _stopped_run(run: Run, client: FakeSqs) -> None:
    """멈추고 받던 long poll 을 끝내 `run()` 이 돌아오게 합니다."""
    run.consumer.stop_intake()
    client.wake()
    with anyio.fail_after(5):
        await run.task


async def test_한_개씩_long_poll_로_받습니다() -> None:
    client = FakeSqs(_body("a"))

    async with running(client, Handler()):
        await _settle()

    assert client.receives[0] == {
        "QueueUrl": URL,
        "MaxNumberOfMessages": 1,
        "WaitTimeSeconds": 20,
        "AttributeNames": ["ApproximateReceiveCount"],
    }


async def test_큐_이름으로_찾은_URL_로_받습니다() -> None:
    client = FakeSqs(queue="heymoa-project-analysis")

    async with running(client, Handler(), event_type=PROJECT_EVENT):
        await _settle()

    assert client.receives[0]["QueueUrl"] == PROJECT_URL


async def test_일꾼이_둘이면_동시에_둘까지_받아_처리합니다() -> None:
    client = FakeSqs(_body("a"), _body("b"), _body("c"))
    handler = Handler()

    async with running(client, handler, workers=2):
        await _settle()

    assert handler.entered == ["a", "b"]


async def test_일꾼이_둘이면_셋째는_받지_않고_큐에_둡니다() -> None:
    client = FakeSqs(_body("a"), _body("b"), _body("c"))

    async with running(client, Handler(), workers=2):
        await _settle()

    assert len(client.receives) == 2


async def test_일꾼이_둘이어도_앞이_끝나면_셋째를_받습니다() -> None:
    client = FakeSqs(_body("a"), _body("b"), _body("c"))
    handler = Handler()

    async with running(client, handler, workers=2):
        await _settle()
        handler.gate("a").set()
        await _settle()

    assert handler.entered == ["a", "b", "c"]


async def test_일꾼이_하나면_앞이_끝나기_전에_둘째를_받지_않습니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler()

    async with running(client, handler, workers=1):
        await _settle()

    assert handler.entered == ["a"]


async def test_일꾼이_하나면_앞이_끝난_뒤_차례로_처리합니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler()

    async with running(client, handler, workers=1):
        await _settle()
        handler.gate("a").set()
        await _settle()

    assert handler.entered == ["a", "b"]


async def test_처리_중인_일꾼은_더_받지_않습니다() -> None:
    client = FakeSqs(_body("a"))

    async with running(client, Handler(), workers=1):
        await _settle()

    assert len(client.receives) == 1


async def test_처리가_끝난_일꾼은_이어서_받습니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    handler.gate("a").set()

    async with running(client, handler, workers=1):
        await _settle()

    assert len(client.receives) == 2


async def test_다른_이벤트와_라벨로_세운_소비자는_자기_이벤트만_처리합니다() -> None:
    client = FakeSqs(_body("p", PROJECT_EVENT), _body("m", EVENT), queue="heymoa-project-analysis")
    handler = Handler()
    handler.gate("p").set()

    async with running(client, handler, event_type=PROJECT_EVENT, label="프로젝트 분석"):
        await _settle()

    assert handler.entered == ["p"]


async def test_다른_이벤트와_라벨로_세운_소비자는_라벨을_로그에_씁니다(caplog: Any) -> None:
    client = FakeSqs(queue="heymoa-project-analysis")
    client.arrive(_body("old", PROJECT_EVENT), received=9)
    handler = Handler(old=False)
    handler.gate("old").set()

    with caplog.at_level(logging.INFO):
        async with running(client, handler, event_type=PROJECT_EVENT, label="프로젝트 분석"):
            await _settle()

    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == [
        "프로젝트 분석 요청이 여러 번 되돌아와 곧 DLQ 로 갈 수 있습니다: request_id=old receive_count=10"
    ]


async def test_처리기가_없는_eventType_은_모르는_것이라_지웁니다() -> None:
    client = FakeSqs(_body("other", "SOMETHING_ELSE"))

    async with running(client, Handler()):
        await _settle()

    assert client.deleted == ["r0"]


async def test_처리기가_없는_eventType_은_처리기를_부르지_않습니다() -> None:
    client = FakeSqs(_body("other", "SOMETHING_ELSE"))
    handler = Handler()

    async with running(client, handler):
        await _settle()

    assert handler.entered == []


async def test_받기_횟수가_10_이상이면_요청마다_ERROR_를_한_번_남깁니다(caplog: Any) -> None:
    client = FakeSqs()
    client.arrive(_body("young"), received=8)
    client.arrive(_body("old"), received=9)
    handler = Handler(young=False, old=False)
    handler.gate("young").set()
    handler.gate("old").set()

    with caplog.at_level(logging.INFO):
        async with running(client, handler):
            await _settle()
            await client.change_message_visibility(
                QueueUrl=URL, ReceiptHandle="r1", VisibilityTimeout=0
            )
            await _settle()

    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == [
        "회의 분석 요청이 여러 번 되돌아와 곧 DLQ 로 갈 수 있습니다: request_id=old receive_count=10"
    ]


async def test_재전달_경고는_본문을_싣지_않습니다(caplog: Any) -> None:
    client = FakeSqs()
    client.arrive(_body("old"), received=9)
    handler = Handler(old=False)
    handler.gate("old").set()

    with caplog.at_level(logging.INFO):
        async with running(client, handler):
            await _settle()

    assert "noteId" not in caplog.text and "0000000000009" not in caplog.text


@pytest.mark.parametrize(
    ("result", "deleted"),
    [(True, ["r0"]), (False, []), (RuntimeError("callback down"), [])],
    ids=["결과를_보냈다", "잠금에_막혔다", "실패했다"],
)
async def test_처리기가_참일_때만_지웁니다(result: bool | Exception, deleted: list[str]) -> None:
    client = FakeSqs(_body("a"))
    handler = Handler(a=result)
    handler.gate("a").set()

    async with running(client, handler):
        await _settle()

    assert client.deleted == deleted


async def test_처리에_실패한_메시지는_지우지_않고_남겨_재전달을_기다립니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler(a=RuntimeError("callback down"))
    handler.gate("a").set()

    async with running(client, handler):
        await _settle()

    assert list(client.hidden) == ["r0"]


async def test_지우기에_실패해도_일꾼은_이어서_받습니다() -> None:
    client = FakeSqs(_body("a"))
    client.delete_error = OSError("sqs down")
    handler = Handler()
    handler.gate("a").set()

    async with running(client, handler):
        await _settle()

    assert len(client.receives) == 2


async def test_처리하는_동안_30초마다_가시성을_120초로_늘립니다() -> None:
    client = FakeSqs(_body("a"))
    clock = Clock()

    async with running(client, Handler(), clock=clock):
        await _settle()
        clock.advance(30)
        await _settle()
        clock.advance(30)
        await _settle()
        extended = list(client.extended)

    assert extended == [("r0", 120), ("r0", 120)]


async def test_30초가_지나기_전에는_가시성을_늘리지_않습니다() -> None:
    client = FakeSqs(_body("a"))

    async with running(client, Handler()):
        await _settle()
        extended = list(client.extended)

    assert extended == []


async def test_가시성은_30초_간격으로_기다립니다() -> None:
    client = FakeSqs(_body("a"))
    clock = Clock()

    async with running(client, Handler(), clock=clock):
        await _settle()

    assert clock.slept == [30]


async def test_가시성_연장이_실패해도_처리는_이어갑니다() -> None:
    client = FakeSqs(_body("a"))
    client.change_error = ConnectionError("sqs down")
    handler = Handler()
    clock = Clock()

    async with running(client, handler, clock=clock):
        await _settle()
        clock.advance(30)
        await _settle()
        handler.gate("a").set()
        await _settle()

    assert client.deleted == ["r0"]


async def test_가시성_연장이_실패하면_경고를_남깁니다(caplog: Any) -> None:
    client = FakeSqs(_body("a"))
    client.change_error = ConnectionError("sqs down")
    clock = Clock()

    with caplog.at_level(logging.WARNING):
        async with running(client, Handler(), clock=clock):
            await _settle()
            clock.advance(30)
            await _settle()

    assert "큐 메시지 가시성을 못 늘렸습니다" in caplog.text


async def _extend_failing(
    client: FakeSqs, times: int, *, observer: QueueConsumerObserver | None = None
) -> None:
    """연장이 `times` 번 매달리게 시계를 돌립니다. 매달림은 호출 상한(실제 시계 0.01초)이 끊습니다."""
    clock = Clock()
    policy = QUEUE_POLICY.model_copy(update={"call_timeout_seconds": 0.01})
    async with running(client, Handler(), clock=clock, observer=observer, queue_policy=policy):
        await _settle()
        for _ in range(times):
            clock.advance(30)
            await asyncio.sleep(0.05)
            await _settle()


async def test_연장_호출이_매달리면_호출_상한_안에_끊고_처리는_이어갑니다(caplog: Any) -> None:
    """botocore 기본값이면 한 호출이 5분 매달려 다음 연장이 없고 메시지가 다시 보입니다."""
    client = FakeSqs(_body("a"))
    client.hang_extend = True
    metrics = Metrics()

    with caplog.at_level(logging.WARNING):
        await _extend_failing(client, 1, observer=metrics.observer)

    assert metrics.sums("heymoa.queue.extend_failure") == {
        (("queue", "heymoa-meeting-analysis"),): 1
    }
    assert [r.levelno for r in caplog.records if "가시성" in r.getMessage()] == [logging.WARNING]


async def test_연장이_연속_3회_실패하면_ERROR_를_한_번_남깁니다(caplog: Any) -> None:
    client = FakeSqs(_body("a"))
    client.hang_extend = True

    with caplog.at_level(logging.WARNING):
        await _extend_failing(client, 4)

    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == [
        "큐 메시지 가시성 연장이 3회 연속 실패해 메시지가 곧 다시 보입니다: "
        "queue=heymoa-meeting-analysis message_id=m0 request_id=a"
    ]


async def test_연장_호출에_걸린_시간만큼_다음_기다림이_짧아집니다() -> None:
    """호출 뒤에 또 30초를 쉬면 매달린 시간만큼 주기가 밀려 알림이 재가시 뒤로 넘어갑니다."""
    client = FakeSqs(_body("a"))
    clock = Clock()

    async def slow(**kwargs: Any) -> None:
        clock.now += 10
        client.extended.append((kwargs["ReceiptHandle"], kwargs["VisibilityTimeout"]))

    client.change_message_visibility = slow  # type: ignore[method-assign]

    async with running(client, Handler(), clock=clock):
        await _settle()
        clock.advance(30)
        await _settle()

    assert clock.slept == [30, 20]


async def test_연장이_성공하면_연속_실패를_처음부터_다시_셉니다(caplog: Any) -> None:
    client = FakeSqs(_body("a"))
    client.change_error = ConnectionError("sqs down")
    clock = Clock()

    with caplog.at_level(logging.WARNING):
        async with running(client, Handler(), clock=clock):
            await _settle()
            for _ in range(2):
                clock.advance(30)
                await _settle()
            client.change_error = None
            clock.advance(30)
            await _settle()
            client.change_error = ConnectionError("sqs down")
            for _ in range(2):
                clock.advance(30)
                await _settle()

    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


async def test_알린_뒤_성공했다가_다시_연속_실패하면_ERROR_를_다시_남깁니다(caplog: Any) -> None:
    """알림은 연속 실패 한 묶음에 한 번입니다. 성공으로 끊겼다가 다시 쌓이면 새 묶음입니다."""
    client = FakeSqs(_body("a"))
    client.change_error = ConnectionError("sqs down")
    clock = Clock()

    with caplog.at_level(logging.WARNING):
        async with running(client, Handler(), clock=clock):
            await _settle()
            for _ in range(3):
                clock.advance(30)
                await _settle()
            client.change_error = None
            clock.advance(30)
            await _settle()
            client.change_error = ConnectionError("sqs down")
            for _ in range(3):
                clock.advance(30)
                await _settle()

    assert len([r for r in caplog.records if r.levelno >= logging.ERROR]) == 2


async def test_연장이_호출_상한_안에_끝나면_실패로_세지_않습니다() -> None:
    client = FakeSqs(_body("a"))
    clock = Clock()
    metrics = Metrics()
    policy = QUEUE_POLICY.model_copy(update={"call_timeout_seconds": 0.5})

    async with running(
        client, Handler(), clock=clock, observer=metrics.observer, queue_policy=policy
    ):
        await _settle()
        clock.advance(30)
        await _settle()

    assert metrics.series("heymoa.queue.extend_failure") == {
        (("queue", "heymoa-meeting-analysis"),): 0
    }


async def test_매달린_연장을_끊은_뒤_처리가_끝나면_메시지를_지웁니다() -> None:
    """끊긴 연장이 처리기까지 취소하면 결과를 냈어도 메시지가 되돌아가 한 번 더 돕니다."""
    client = FakeSqs(_body("a"))
    client.hang_extend = True
    handler = Handler()
    clock = Clock()
    policy = QUEUE_POLICY.model_copy(update={"call_timeout_seconds": 0.01})

    async with running(client, handler, clock=clock, queue_policy=policy):
        await _settle()
        clock.advance(30)
        await asyncio.sleep(0.05)
        await _settle()
        handler.gate("a").set()
        await _settle()

    assert (client.deleted, client.messages) == (["r0"], [])


async def test_소비자를_만들면_busy_와_연장_실패_계열이_0_으로_먼저_있습니다() -> None:
    """첫 사건 때 계열이 생기면 increase() 가 그 표본을 놓쳐 14일간 0건이 「관측 못 함」이 됩니다."""
    metrics = Metrics()

    async with running(FakeSqs(), Handler(), observer=metrics.observer):
        await _settle()

    assert (
        metrics.series("heymoa.queue.message"),
        metrics.series("heymoa.queue.extend_failure"),
    ) == (
        {_outcome("kept", "busy"): 0},
        {(("queue", "heymoa-meeting-analysis"),): 0},
    )


def test_읽기_시한이_long_poll_보다_짧으면_소비자를_만들지_않습니다() -> None:
    with pytest.raises(ValueError, match="long poll"):
        AnalysisQueueConsumer(
            FakeSqs().open,
            "q",
            Handler(),
            workers=1,
            event_type=EVENT,
            label=LABEL,
            observer=QueueConsumerObserver(),
            queue_policy=QUEUE_POLICY.model_copy(update={"read_timeout_seconds": 20}),
        )


async def test_도중에_꺼지면_지우지_않고_가시성을_0_으로_돌려_다른_태스크가_곧바로_받게_합니다() -> (
    None
):
    client = FakeSqs(_body("a"))

    async with running(client, Handler()):
        await _settle()

    assert (client.deleted, client.extended) == ([], [("r0", 0)])


async def test_꺼질_때_가시성을_못_돌려도_종료는_막히지_않습니다(caplog: Any) -> None:
    client = FakeSqs(_body("a"))
    client.change_error = ConnectionError("sqs down")

    with caplog.at_level(logging.WARNING):
        async with running(client, Handler()):
            await _settle()

    assert "ConnectionError" in caplog.text


async def test_멈추면_받던_long_poll_을_끊지_않고_끝나길_기다립니다() -> None:
    client = FakeSqs()

    async with running(client, Handler()) as run:
        await _settle()
        run.consumer.stop_intake()
        await _settle()

        assert not run.task.done()


async def test_멈춘_뒤_long_poll_이_빈_응답으로_끝나면_돌아옵니다() -> None:
    client = FakeSqs()

    async with running(client, Handler()) as run:
        await _settle()
        await _stopped_run(run, client)

    assert run.task.done()


async def test_멈춘_뒤_long_poll_이_끝나도_새로_받지_않습니다() -> None:
    client = FakeSqs()

    async with running(client, Handler()) as run:
        await _settle()
        await _stopped_run(run, client)

    assert len(client.receives) == 1


async def test_멈추면_클라이언트를_닫습니다() -> None:
    client = FakeSqs()

    async with running(client, Handler()) as run:
        await _settle()
        await _stopped_run(run, client)

    assert client.closed


async def test_멈춘_뒤_받은_메시지는_처리하지도_지우지도_않고_곧바로_되돌립니다() -> None:
    """120초 숨기지 않고 곧바로 다른 태스크에 넘깁니다."""
    client = FakeSqs()
    handler = Handler()

    async with running(client, handler) as run:
        await _settle()
        run.consumer.stop_intake()
        client.arrive(_body("a"))
        await _settle()

    assert (handler.entered, client.deleted, client.extended) == ([], [], [("r0", 0)])


async def test_멈춘_뒤_메시지를_되돌리면_일꾼이_끝나_돌아옵니다() -> None:
    client = FakeSqs()

    async with running(client, Handler()) as run:
        await _settle()
        run.consumer.stop_intake()
        client.arrive(_body("a"))
        with anyio.fail_after(5):
            await run.task

    assert run.task.done()


async def test_멈춰도_처리_중인_분석은_끝내고_지웁니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()

    async with running(client, handler) as run:
        await _settle()
        run.consumer.stop_intake()
        handler.gate("a").set()
        with anyio.fail_after(5):
            await run.task

    assert client.deleted == ["r0"]


async def test_멈추면_처리를_마친_일꾼은_더_받지_않습니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()

    async with running(client, handler) as run:
        await _settle()
        run.consumer.stop_intake()
        handler.gate("a").set()
        with anyio.fail_after(5):
            await run.task

    assert len(client.receives) == 1


async def test_멈추면_상한_시간만큼_기다렸다_취소합니다() -> None:
    client = FakeSqs(_body("a"))
    clock = Clock()

    async with running(client, Handler(), clock=clock, drain_seconds=90) as run:
        await _settle()
        run.consumer.stop_intake()
        await _settle()

    assert clock.slept[-1] == 90


async def test_여러_번_멈춰도_상한은_한_번만_겁니다() -> None:
    client = FakeSqs(_body("a"))
    clock = Clock()

    async with running(client, Handler(), clock=clock) as run:
        await _settle()
        run.consumer.stop_intake()
        run.consumer.stop_intake()
        await _settle()

    assert clock.slept.count(90) == 1


async def test_멈춘_뒤_상한_전에는_도는_분석을_기다립니다() -> None:
    client = FakeSqs(_body("a"))

    async with running(client, Handler()) as run:
        await _settle()
        run.consumer.stop_intake()
        await _settle()

        assert not run.task.done()


async def test_멈춘_뒤_상한을_넘기면_스스로_끝납니다() -> None:
    """밖에서 취소하지 않습니다 — 상한이 일꾼을 취소하고 `run()` 은 정상으로 돌아옵니다."""
    client = FakeSqs(_body("a"))
    clock = Clock()

    async with running(client, Handler(), clock=clock) as run:
        await _settle()
        run.consumer.stop_intake()
        await _settle()
        clock.advance(90)
        with anyio.fail_after(5):
            await run.task

    assert not run.task.cancelled()


async def test_멈춘_뒤_상한을_넘긴_분석은_지우지_않고_곧바로_되돌립니다() -> None:
    """다른 태스크가 곧바로 받게 합니다."""
    client = FakeSqs(_body("a"))
    clock = Clock()

    async with running(client, Handler(), clock=clock) as run:
        await _settle()
        run.consumer.stop_intake()
        await _settle()
        clock.advance(90)
        with anyio.fail_after(5):
            await run.task

    assert (client.deleted, client.extended) == ([], [("r0", 0)])


async def _cancel_after_result() -> FakeSqs:
    """처리기가 참을 돌려준 뒤 가시성 연장이 아직 끝나지 않은 사이에 상한 취소가 오는 자리입니다."""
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
        await anyio.lowlevel.checkpoint()

    async def delivered(payload: Mapping[str, Any]) -> bool:
        returned.set()
        return True

    consumer = AnalysisQueueConsumer(
        client.open,
        client.queue,
        delivered,
        workers=1,
        sleep=sleep,
        drain_seconds=90,
        event_type=EVENT,
        label=LABEL,
        observer=QueueConsumerObserver(),
        queue_policy=QUEUE_POLICY,
    )
    task = asyncio.create_task(consumer.run())
    await returned.wait()
    await _settle()
    assert client.deleted == [], "가시성 연장이 끝나기를 기다리는 중입니다"

    consumer.stop_intake()
    drained.set()
    await _settle()
    extension.set()
    with anyio.fail_after(5):
        await task
    return client


async def test_결과를_보낸_뒤_상한_취소가_와도_지웁니다() -> None:
    """되돌리면 결과를 이미 보낸 요청이 다시 와 LLM 을 한 번 더 돕니다."""
    client = await _cancel_after_result()

    assert client.deleted == ["r0"]


async def test_결과를_보낸_뒤_상한_취소가_와도_되돌리지_않습니다() -> None:
    client = await _cancel_after_result()

    assert ("r0", 0) not in client.extended


async def test_큐를_못_찾으면_재시도_간격만큼_쉬어_갑니다() -> None:
    client = FakeSqs()
    client.queue_error = OSError("sqs down")
    clock = Clock()

    async with running(client, Handler(), clock=clock):
        await _settle()

    assert clock.slept == [5.0]


async def test_쉰_뒤에는_큐를_다시_찾아_받습니다() -> None:
    client = FakeSqs()
    client.queue_error = OSError("sqs down")
    clock = Clock()

    async with running(client, Handler(), clock=clock):
        await _settle()
        client.queue_error = None
        clock.advance(5.0)
        await _settle()

    assert len(client.receives) == 1


async def test_받기가_5분_넘게_이어서_실패하면_ERROR_를_한_번_남깁니다(caplog: Any) -> None:
    client = FakeSqs()
    client.queue_error = OSError("sqs down")
    clock = Clock()

    with caplog.at_level(logging.WARNING):
        async with running(client, Handler(), clock=clock):
            await _settle()
            for now in (300, 600):
                clock.now = now
                clock.advance(5.0)
                await _settle()

    assert [r.levelno for r in caplog.records if r.levelno >= logging.ERROR] == [logging.ERROR]


async def test_받기_실패가_5분_안이면_ERROR_를_남기지_않습니다(caplog: Any) -> None:
    client = FakeSqs()
    client.queue_error = OSError("sqs down")
    clock = Clock()

    with caplog.at_level(logging.WARNING):
        async with running(client, Handler(), clock=clock):
            await _settle()
            clock.now = 299
            clock.advance(5.0)
            await _settle()

    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


class Metrics:
    """메모리에 쌓은 지표입니다. 합계는 레이블 묶음별로, 히스토그램은 건수만 봅니다."""

    def __init__(self) -> None:
        self.reader = InMemoryMetricReader()
        self.provider = MeterProvider(metric_readers=[self.reader])
        self.observer = QueueConsumerObserver(self.provider.get_meter("test"))

    def sums(self, name: str) -> dict[tuple[tuple[str, Any], ...], int]:
        """실제로 센 것만입니다. 0 으로 먼저 등록한 계열은 `series()` 가 봅니다."""
        return {labels: value for labels, value in self.series(name).items() if value}

    def series(self, name: str) -> dict[tuple[tuple[str, Any], ...], int]:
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

    async with running(client, handler, observer=metrics.observer):
        await _settle()

    assert metrics.sums("heymoa.queue.message") == {
        _outcome("deleted", "handled"): 1,
        _outcome("kept", "busy"): 1,
        _outcome("kept", "failed"): 1,
    }


async def test_처리_시간을_메시지마다_한_번_셉니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler()
    metrics = Metrics()
    handler.gate("a").set()
    handler.gate("b").set()

    async with running(client, handler, observer=metrics.observer):
        await _settle()

    assert metrics.histogram_count("heymoa.queue.message.duration") == 2


async def test_지우지_못한_메시지는_따로_셉니다() -> None:
    client = FakeSqs(_body("a"))
    client.delete_error = OSError("sqs down")
    handler = Handler()
    handler.gate("a").set()
    metrics = Metrics()

    async with running(client, handler, observer=metrics.observer):
        await _settle()

    assert metrics.sums("heymoa.queue.message") == {_outcome("delete_failed", "handled"): 1}


async def test_받기_실패를_셉니다() -> None:
    client = FakeSqs()
    client.queue_error = OSError("sqs down")
    metrics = Metrics()

    async with running(client, Handler(), observer=metrics.observer):
        await _settle()

    assert metrics.sums("heymoa.queue.receive_failure") == {
        (("error_type", "OSError"), ("queue", "heymoa-meeting-analysis")): 1
    }


async def test_처리_실패를_오류_유형과_함께_셉니다() -> None:
    """남긴 이유가 `failed` 하나로 뭉치면 무엇이 DLQ 로 가고 있는지 지표로 못 가립니다."""
    client = FakeSqs(_body("a"))
    handler = Handler(a=RuntimeError("callback 실패"))
    handler.gate("a").set()
    metrics = Metrics()

    async with running(client, handler, observer=metrics.observer):
        await _settle()

    assert metrics.sums("heymoa.queue.handler_failure") == {
        (("error_type", "RuntimeError"), ("queue", "heymoa-meeting-analysis")): 1
    }


async def test_멈춘_뒤_되돌린_메시지를_셉니다() -> None:
    client = FakeSqs()
    metrics = Metrics()

    async with running(client, Handler(), observer=metrics.observer) as run:
        await _settle()
        run.consumer.stop_intake()
        client.arrive(_body("a"))
        await _settle()

    assert metrics.sums("heymoa.queue.message") == {_outcome("returned", "shutdown"): 1}


async def test_지우기가_시간을_넘기면_지우지_못한_것으로_셉니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSqs(_body("a"))
    client.hang_delete = True
    handler = Handler()
    handler.gate("a").set()
    metrics = Metrics()
    monkeypatch.setattr(TIMEOUT_MODULE, 0)

    async with running(client, handler, observer=metrics.observer):
        await _settle()

    assert metrics.sums("heymoa.queue.message") == {_outcome("delete_failed", "handled"): 1}


async def test_되돌리기가_시간을_넘기면_되돌리지_못한_것으로_한_번만_셉니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSqs(_body("a"))
    client.hang_return = True
    metrics = Metrics()
    monkeypatch.setattr(TIMEOUT_MODULE, 0)

    async with running(client, Handler(), observer=metrics.observer):
        await _settle()

    assert metrics.sums("heymoa.queue.message") == {_outcome("return_failed", "shutdown"): 1}


async def test_클라이언트를_못_열어도_쉰_뒤_다시_열어_받습니다() -> None:
    client = FakeSqs()
    clock = Clock()
    opens = 0

    @asynccontextmanager
    async def flaky() -> AsyncGenerator[FakeSqs]:
        nonlocal opens
        opens += 1
        if opens == 1:
            raise OSError("sqs down")
        async with client.open() as opened:
            yield opened

    consumer = AnalysisQueueConsumer(
        flaky,
        client.queue,
        Handler(),
        workers=1,
        event_type=EVENT,
        label=LABEL,
        observer=QueueConsumerObserver(),
        queue_policy=QUEUE_POLICY,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    run = Run(consumer)
    try:
        await _settle()
        clock.advance(5.0)
        await _settle()
        assert len(client.receives) == 1
    finally:
        run.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run.task


# --- 실패 경로: 한 일꾼의 실패가 다른 일꾼과 자기 다음 메시지를 막지 않는다 ---------------------


async def test_일꾼이_둘일_때_한_처리기가_던져도_다른_일꾼은_끝까지_처리해_지웁니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler(a=RuntimeError("callback down"))
    handler.gate("a").set()
    handler.gate("b").set()

    async with running(client, handler, workers=2):
        await _settle()

    assert client.deleted == ["r1"]


async def test_일꾼이_둘일_때_한_일꾼이_던진_뒤에도_그_일꾼이_다음_메시지를_받습니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler(a=RuntimeError("callback down"))
    handler.gate("a").set()

    async with running(client, handler, workers=2):
        await _settle()
        client.arrive(_body("c"))
        await _settle()

    assert handler.entered == ["a", "b", "c"]


async def test_처리기가_던진_뒤에도_같은_일꾼이_다음_메시지를_받아_지웁니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler(a=RuntimeError("callback down"))
    handler.gate("a").set()
    handler.gate("b").set()

    async with running(client, handler, workers=1):
        await _settle()

    assert client.deleted == ["r1"]


async def test_지우기에_실패한_뒤에도_일꾼은_다음_메시지를_처리해_지웁니다() -> None:
    client = FakeSqs(_body("a"))
    client.delete_error = OSError("sqs down")
    handler = Handler()
    handler.gate("a").set()
    handler.gate("b").set()

    async with running(client, handler, workers=1):
        await _settle()
        client.delete_error = None
        client.arrive(_body("b"))
        await _settle()

    assert client.deleted == ["r1"]


async def test_처리가_끝나면_가시성_연장_루프도_멈춥니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler()
    handler.gate("a").set()
    clock = Clock()

    async with running(client, handler, clock=clock):
        await _settle()
        clock.advance(30)
        await _settle()

    assert client.extended == []


async def test_처리가_던져_끝나도_가시성_연장_루프는_멈춥니다() -> None:
    client = FakeSqs(_body("a"))
    handler = Handler(a=RuntimeError("callback down"))
    handler.gate("a").set()
    clock = Clock()

    async with running(client, handler, clock=clock):
        await _settle()
        clock.advance(30)
        await _settle()

    assert client.extended == []


async def test_본문이_JSON_이_아니면_지우지_않고_남깁니다() -> None:
    client = FakeSqs("not json")

    async with running(client, Handler()):
        await _settle()

    assert (client.deleted, list(client.hidden)) == ([], ["r0"])


async def test_본문이_JSON_이_아니면_처리기를_부르지_않습니다() -> None:
    client = FakeSqs("not json")
    handler = Handler()

    async with running(client, handler):
        await _settle()

    assert handler.entered == []


async def test_본문을_못_읽은_뒤에도_일꾼은_다음_메시지를_처리해_지웁니다() -> None:
    client = FakeSqs("not json", _body("b"))
    handler = Handler()
    handler.gate("b").set()

    async with running(client, handler, workers=1):
        await _settle()

    assert client.deleted == ["r1"]


async def test_payload_가_없는_봉투도_남기고_일꾼은_산다() -> None:
    client = FakeSqs(json.dumps({"eventType": EVENT}), _body("b"))
    handler = Handler()
    handler.gate("b").set()

    async with running(client, handler, workers=1):
        await _settle()

    assert (list(client.hidden), client.deleted) == (["r0"], ["r1"])


async def test_일꾼이_둘이고_한쪽_처리기가_매달려도_다른_일꾼은_이어서_받습니다() -> None:
    client = FakeSqs(_body("a"), _body("b"))
    handler = Handler()
    handler.gate("b").set()

    async with running(client, handler, workers=2):
        await _settle()
        client.arrive(_body("c"))
        handler.gate("c").set()
        await _settle()

    assert client.deleted == ["r1", "r2"]


def test_일꾼이_하나도_없으면_소비자를_만들지_않습니다() -> None:
    with pytest.raises(ValueError, match="일꾼"):
        AnalysisQueueConsumer(
            FakeSqs().open,
            "q",
            Handler(),
            workers=0,
            event_type=EVENT,
            label=LABEL,
            observer=QueueConsumerObserver(),
            queue_policy=QUEUE_POLICY,
        )


class _Gate:
    """루프 지연 감시의 대역입니다. 열기 전에는 받지 않게 합니다."""

    def __init__(self, *, opened: bool = False) -> None:
        self.opened = opened

    def has_room(self) -> bool:
        return self.opened


async def test_루프가_막힌_동안에는_새_메시지를_받지_않습니다() -> None:
    client, gate = FakeSqs(_body("r1")), _Gate()
    async with running(client, Handler(), intake=gate):
        await _settle()
        assert client.receives == []


async def test_루프가_풀리면_다시_받습니다() -> None:
    client, gate, clock = FakeSqs(_body("r1")), _Gate(), Clock()
    async with running(client, Handler(), intake=gate, clock=clock):
        await _settle()
        gate.opened = True
        clock.advance(PROBE_SECONDS)
        await _settle()
        assert len(client.receives) >= 1


async def test_받은_뒤에_루프가_막혀도_받은_메시지는_끝까지_처리해_지웁니다() -> None:
    client, gate, handler = FakeSqs(_body("r1")), _Gate(opened=True), Handler()
    async with running(client, handler, intake=gate):
        await _settle()
        gate.opened = False
        handler.gate("r1").set()
        await _settle()
        assert client.deleted == ["r0"]


async def test_문턱을_기다리다_멈추면_문턱이_열려도_새로_받지_않습니다() -> None:
    client, gate, clock = FakeSqs(_body("r1")), _Gate(), Clock()
    async with running(client, Handler(), intake=gate, clock=clock) as run:
        await _settle()
        run.consumer.stop_intake()
        gate.opened = True
        clock.advance(PROBE_SECONDS)
        await _settle()
        assert client.receives == []


async def test_문턱이_닫힌_채_멈추면_상한을_기다리지_않고_돌아옵니다() -> None:
    client, gate, clock = FakeSqs(_body("r1")), _Gate(), Clock()
    async with running(client, Handler(), intake=gate, clock=clock) as run:
        await _settle()
        run.consumer.stop_intake()
        clock.advance(PROBE_SECONDS)
        # 종료 상한(90초)을 기다리면 가짜 시계가 안 넘어가 이 짧은 실제 시간 안에 못 끝납니다.
        await asyncio.wait_for(asyncio.shield(run.task), timeout=1)
        assert run.task.done()


async def test_동일_큐에서_일반_분석과_삭제_재연결을_각_처리기로_전달합니다() -> None:
    event = "NOTE_DELETION_RECONNECTION_REQUESTED"
    client = FakeSqs(_body("analysis"), _body("reconnect", event))
    analysis, reconnect = Handler(), Handler()
    analysis.gate("analysis").set()
    reconnect.gate("reconnect").set()
    async with running(client, analysis, additional_handlers={event: reconnect}) as run:
        await _settle()
        assert (analysis.entered, reconnect.entered, client.deleted) == (
            ["analysis"],
            ["reconnect"],
            ["r0", "r1"],
        )
        await _stopped_run(run, client)


async def test_삭제_재연결_실패는_메시지를_남기고_다음_일반_분석을_처리합니다() -> None:
    event = "NOTE_DELETION_RECONNECTION_REQUESTED"
    client = FakeSqs(_body("reconnect", event), _body("analysis"))
    analysis, reconnect = Handler(), Handler(reconnect=ValueError("계약 오류"))
    analysis.gate("analysis").set()
    reconnect.gate("reconnect").set()
    async with running(client, analysis, additional_handlers={event: reconnect}) as run:
        await _settle()
        assert (reconnect.entered, analysis.entered, client.deleted) == (
            ["reconnect"],
            ["analysis"],
            ["r1"],
        )
        await _stopped_run(run, client)
