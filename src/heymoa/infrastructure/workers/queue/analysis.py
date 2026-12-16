"""분석 요청 큐 하나를 고정 일꾼으로 소비하고, 멈출 때 도는 분석을 마감합니다."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

import anyio
from anyio.abc import TaskGroup

from heymoa.application.policies.runtime import AnalysisQueuePolicy
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.workers.loop_lag import PROBE_SECONDS
from heymoa.infrastructure.workers.queue.dispatch import (
    DELETABLE,
    Handler,
    MessageDispatcher,
    Verdict,
)
from heymoa.infrastructure.workers.queue.messages import WAIT_SECONDS, QueueMessages, request_id
from heymoa.infrastructure.workers.queue.receive_health import ReceiveHealth

__all__ = ["AnalysisQueueConsumer", "IntakeGate"]

logger = logging.getLogger(__name__)

type AnalysisHandler = Callable[[Mapping[str, Any]], Awaitable[bool]]

DRAIN_SECONDS = 90
"""멈춘 뒤 도는 분석을 기다리는 상한입니다. 턴 드레인과 같은 때 시작해 ECS stopTimeout(120초) 안에서
취소·되돌림(각 3초)까지 끝납니다."""
REDELIVERY_ALERT_COUNT = 10
"""maxReceiveCount 20 의 절반입니다. 여기부터는 곧 DLQ 로 갈 수 있어 ERROR 로 알립니다."""


class IntakeGate(Protocol):
    def has_room(self) -> bool:
        """지금 새 메시지를 받아도 되는지 돌려줍니다."""
        ...


class AnalysisQueueConsumer:
    """분석 요청 큐 하나를 고정 일꾼 `workers` 개로 소비합니다.

    `stop_intake()` 뒤에 받은 메시지는 처리하지 않고 곧바로 되돌립니다.

    Args:
        event_type: 처리할 분석 요청 사건입니다. `additional_handlers` 에 등록한 사건도 처리합니다.
        label: 로그에 쓰는 이름입니다.
        queue_policy: 가시성 · 연장 주기 · 호출 시한을 정합니다.
    """

    def __init__(
        self,
        client_factory: Callable[[], AbstractAsyncContextManager[Any]],
        queue_name: str,
        handler: AnalysisHandler,
        *,
        workers: int,
        event_type: str,
        additional_handlers: Mapping[str, Handler] | None = None,
        label: str,
        observer: QueueConsumerObserver,
        queue_policy: AnalysisQueuePolicy,
        retry_seconds: float = 5.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        drain_seconds: float = DRAIN_SECONDS,
        intake: IntakeGate | None = None,
    ) -> None:
        if workers < 1:
            raise ValueError("분석 큐 일꾼은 하나 이상이어야 합니다")
        if queue_policy.read_timeout_seconds <= WAIT_SECONDS:
            raise ValueError(
                "SQS 읽기 시한이 수신 long poll 보다 길어야 정상 수신이 잘리지 않습니다"
            )
        handlers = dict(additional_handlers or {})
        if event_type in handlers:
            raise ValueError("기본 분석 이벤트 처리기를 덮어쓸 수 없습니다")
        handlers[event_type] = handler
        self._dispatcher = MessageDispatcher(handlers, queue_name=queue_name, observer=observer)
        self._health = ReceiveHealth(queue_name, observer=observer, monotonic=monotonic)
        self._open_client = client_factory
        self._queue_name = queue_name
        self._observer = observer
        self._workers = workers
        self._label = label
        self._queue_policy = queue_policy
        self._retry_seconds = retry_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._drain_seconds = drain_seconds
        self._intake = intake
        self._stopped = False
        self._group: TaskGroup | None = None
        self._deadline: TaskGroup | None = None
        self._failing_workers: set[int] = set()
        self._redelivery_alerted: set[str] = set()
        observer.register_queue(queue_name)

    def is_stopped(self) -> bool:
        """`stop_intake()` 를 불렀는지 돌려줍니다."""
        return self._stopped

    def stop_intake(self) -> None:
        """새 메시지를 더 받지 않습니다. 여러 번 불러도 됩니다."""
        if self._stopped:
            return
        self._stopped = True
        if self._deadline is not None:
            self._deadline.start_soon(self._cancel_after_drain)

    async def run(self) -> None:
        """일꾼들을 돌립니다. `stop_intake()` 뒤에는 도는 분석이 끝나야 돌아오고, 상한을 넘기면 취소해 곧바로 되돌립니다."""
        async with anyio.create_task_group() as deadline:
            self._deadline = deadline
            while not self._stopped:
                try:
                    await self._serve()
                except Exception as error:  # noqa: BLE001
                    self._health.report_failure(error)
                    await self._sleep(self._retry_seconds)
            deadline.cancel_scope.cancel()
        self._deadline = None

    async def _serve(self) -> None:
        async with self._open_client() as client:
            messages = QueueMessages(
                client,
                self._queue_name,
                observer=self._observer,
                sleep=self._sleep,
                monotonic=self._monotonic,
            )
            async with anyio.create_task_group() as group:
                self._group = group
                for worker in range(self._workers):
                    group.start_soon(self._work, worker, messages)

    async def _cancel_after_drain(self) -> None:
        await self._sleep(self._drain_seconds)
        if self._group is not None:
            logger.warning("종료 상한 안에 못 끝낸 %s을 취소하고 되돌립니다", self._label)
            self._group.cancel_scope.cancel()

    async def _work(self, worker: int, messages: QueueMessages) -> None:
        """일꾼 하나를 돌립니다. 실패는 일꾼마다 따로 셉니다."""
        while not self._stopped:
            if self._intake is not None and not self._intake.has_room():
                await self._sleep(PROBE_SECONDS)
                continue
            try:
                await self._take_one(messages, await messages.find_queue_url())
            except Exception as error:  # noqa: BLE001
                self._failing_workers.add(worker)
                self._health.report_failure(error)
                await self._sleep(self._retry_seconds)
            else:
                self._failing_workers.discard(worker)
                if not self._failing_workers:
                    self._health.report_recovery()

    async def _take_one(self, messages: QueueMessages, queue_url: str) -> None:
        """메시지 하나를 받아 처리합니다. 받기 실패는 그대로 올리고, 받은 뒤의 실패는 여기서 끝냅니다."""
        for message in await messages.receive_messages(queue_url):
            if self._stopped:
                await messages.return_now(queue_url, message, "shutdown")
                continue
            self._alert_redelivered(message)
            await self._process(messages, queue_url, message)

    async def _process(
        self, messages: QueueMessages, queue_url: str, message: Mapping[str, Any]
    ) -> None:
        verdict: Verdict | None = None
        started = self._monotonic()
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(messages.keep_invisible, queue_url, message, self._queue_policy)
                verdict = await self._dispatcher.handle(message)
                group.cancel_scope.cancel()
        except asyncio.CancelledError:
            if verdict in DELETABLE:
                await self._delete_now(messages, queue_url, message, verdict)
            else:
                await messages.return_now(queue_url, message, "shutdown")
            raise
        finally:
            self._observer.report_duration(self._queue_name, self._monotonic() - started)
        if verdict in DELETABLE:
            await self._delete_now(messages, queue_url, message, verdict)
        elif verdict is not None:
            messages.report_message("kept", verdict)

    async def _delete_now(
        self, messages: QueueMessages, queue_url: str, message: Mapping[str, Any], reason: str
    ) -> None:
        await messages.delete_now(queue_url, message, reason)
        self._redelivery_alerted.discard(str(message.get("MessageId")))

    def _alert_redelivered(self, message: Mapping[str, Any]) -> None:
        """받기 횟수가 문턱을 넘은 메시지를 한 번 알립니다."""
        count = int(message.get("Attributes", {}).get("ApproximateReceiveCount", 0))
        message_id = str(message.get("MessageId"))
        if count < REDELIVERY_ALERT_COUNT or message_id in self._redelivery_alerted:
            return
        self._redelivery_alerted.add(message_id)
        logger.error(
            "%s 요청이 여러 번 되돌아와 곧 DLQ 로 갈 수 있습니다: request_id=%s receive_count=%d",
            self._label,
            request_id(message),
            count,
        )
